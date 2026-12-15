"""Glue between the verifier and the application: build a ledger from what the
caller knows, pick the tiers the settings allow, store the result."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.citation import (
    CitationSettings,
    CitationVerification,
    answer_hash,
)

from .models import VerificationResult
from .passages import PassageLedger, ledger_from_search_results
from .text import find_markers, mask_code
from .verifier import EmbedFn, EntailFn, VerifierOptions, verify_answer

_FETCH: Dict[str, str] = {
    "source": "SELECT id, title, full_text AS text FROM source WHERE id IN $ids",
    "note": "SELECT id, title, content AS text FROM note WHERE id IN $ids",
    "source_insight": (
        "SELECT id, insight_type AS title, content AS text, source FROM source_insight WHERE id IN $ids"
    ),
}


async def fetch_records(ref_ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """Load the text of cited records, keyed by id. Unknown ids are absent."""
    by_table: Dict[str, List[str]] = {}
    for ref_id in dict.fromkeys(ref_ids):
        table = ref_id.split(":", 1)[0]
        if table in _FETCH:
            by_table.setdefault(table, []).append(ref_id)
    found: Dict[str, Dict[str, Any]] = {}
    for table, ids in by_table.items():
        try:
            rows = await repo_query(
                _FETCH[table], {"ids": [ensure_record_id(i) for i in ids]}
            )
        except Exception as e:
            # A lookup failure must not turn real citations into "not found".
            logger.warning(
                f"Citation verification: could not load {table} records: {e}"
            )
            raise
        for row in rows:
            found[str(row["id"])] = row
    return found


async def add_cited_records(answer: str, ledger: PassageLedger) -> None:
    """Load cited records that exist but were not supplied, marked as such, so
    a real id is never reported as ``citation_not_found``."""
    missing = [
        m.ref_id for m in find_markers(mask_code(answer)) if m.ref_id not in ledger
    ]
    if not missing:
        return
    for ref_id, row in (await fetch_records(missing)).items():
        text = row.get("text")
        ledger.add(
            ref_id,
            text
            if isinstance(text, str) and text.strip()
            else (row.get("title") or ref_id),
            title=row.get("title"),
            parent_id=str(row["source"]) if row.get("source") else None,
            supplied=False,
        )


async def ledger_for_search_results(results: List[Dict[str, Any]]) -> PassageLedger:
    """Ledger for an Ask run: anchor each matched chunk in its record's text."""
    ids = [str(row.get("id")) for row in results if row.get("id")]
    try:
        records = await fetch_records(ids)
    except Exception:
        records = {}
    texts = {
        ref_id: row["text"]
        for ref_id, row in records.items()
        if isinstance(row.get("text"), str)
    }
    return ledger_from_search_results(results, texts)


async def _embed_fn(settings: CitationSettings) -> Optional[EmbedFn]:
    if not settings.use_embeddings:
        return None
    try:
        from open_notebook.ai.models import model_manager

        if not await model_manager.get_embedding_model():
            return None
    except Exception as e:
        logger.debug(f"Citation verification: no embedding model available: {e}")
        return None

    async def embed(texts: List[str]) -> List[List[float]]:
        from open_notebook.utils.embedding import generate_embeddings

        return await generate_embeddings(texts)

    return embed


def _entail_fn(
    settings: CitationSettings, llm_entailment: Optional[bool]
) -> Optional[EntailFn]:
    enabled = settings.llm_entailment if llm_entailment is None else llm_entailment
    if not enabled:
        return None
    from .entailment import make_entailment_fn

    return make_entailment_fn(settings.entailment_model)


async def run_verification(
    answer: str,
    ledger: PassageLedger,
    *,
    settings: Optional[CitationSettings] = None,
    llm_entailment: Optional[bool] = None,
    resolve_missing: bool = True,
) -> VerificationResult:
    settings = settings or await CitationSettings.get_instance()
    if resolve_missing:
        await add_cited_records(answer, ledger)
    return await verify_answer(
        answer,
        ledger,
        options=VerifierOptions(flag_uncited=bool(settings.flag_uncited)),
        embed=await _embed_fn(settings),
        entail=_entail_fn(settings, llm_entailment),
    )


async def store_verification(
    session_id: str,
    answer: str,
    result: VerificationResult,
    message_id: Optional[str] = None,
) -> CitationVerification:
    digest = answer_hash(answer)
    existing = (await CitationVerification.find(session_id, [digest])).get(digest)
    record = existing or CitationVerification(
        session_id=session_id, answer_hash=digest, result={}
    )
    # Stale flags belong to the record (set by re-sync), not to the result;
    # a fresh verification was made against the current text, so it has none.
    record.result = result.model_dump(mode="json", exclude={"stale_passages"})
    record.stale_passages = []
    record.message_id = message_id
    await record.save()
    return record
