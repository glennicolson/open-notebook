"""Per-notebook knowledge graph for graph retrieval (LightRAG-style, ADR-032).

Building: every chunk of a notebook's sources (``source_embedding`` rows) is
sent to the transformation model, which lists the entities in it and the
relations between them as JSON. Entities are merged by normalized name into
``kg_entity``, relations by endpoint pair into ``kg_relation``, and each
entity's appearance in a chunk is a ``kg_mention`` edge to the source with the
chunk's ``order``. Runs are incremental: a chunk whose content hash is already
in ``kg_build.done`` is skipped, and one run reads at most
``MAX_CHUNKS_PER_RUN`` chunks.

Retrieval needs no model call: query terms are matched against entity names
and descriptions (local mode) and relation keywords and descriptions (global
mode), optionally with vector similarity on entity embeddings, and the chunks
those entities are mentioned in are ranked and returned as passages.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from ai_prompter import Prompter
from loguru import logger
from surrealdb import RecordID

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    ConfigurationError,
    ContextLengthExceededError,
    IncompleteGenerationError,
    NotFoundError,
    OpenNotebookError,
    QuotaExceededError,
)
from open_notebook.observability.context import usage_scope
from open_notebook.utils import clean_thinking_content
from open_notebook.utils.llm_text import generate_text

# --- Limits ------------------------------------------------------------------

#: Chunks read by one build run; run again to continue with the rest.
MAX_CHUNKS_PER_RUN = 400
#: Characters of a chunk sent to the model.
MAX_CHUNK_CHARS = 8000
#: Output tokens allowed for one extraction answer.
EXTRACTION_MAX_TOKENS = 2048
MAX_ENTITIES_PER_CHUNK = 20
MAX_RELATIONS_PER_CHUNK = 30
MAX_NAME_CHARS = 100
MAX_TYPE_CHARS = 32
MAX_DESCRIPTION_CHARS = 500
MAX_MERGED_DESCRIPTION_CHARS = 1500
MAX_KEYWORDS = 12
MAX_WEIGHT = 10.0
MAX_MERGED_WEIGHT = 100.0
#: Entity embeddings written per run (only when an embedding model is set).
MAX_EMBEDDINGS_PER_RUN = 1000
#: Rows loaded to score a question against.
MAX_ENTITIES_SCANNED = 5000
MAX_RELATIONS_SCANNED = 10000
#: Progress is written (and cancellation checked) every this many chunks.
PROGRESS_EVERY = 5

_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)
_TERM_RE = re.compile(r"[^\W_]+(?:['\-][^\W_]+)*", re.UNICODE)
_STOPWORDS = frozenset(
    """a about above after again against all am an and any are as at be because
    been before being below between both but by can could did do does doing down
    during each few for from further had has have having he her here hers him
    his how i if in into is it its itself just me more most my no nor not now of
    off on once only or other our ours out over own same she should so some
    such than that the their theirs them then there these they this those
    through to too under until up very was we were what when where which while
    who whom why will with would you your yours tell explain describe give show
    please know""".split()
)


# --- Names and terms ---------------------------------------------------------


def normalize_name(name: str) -> str:
    """The merge key of an entity: case-folded, whitespace collapsed."""
    return " ".join(str(name).split()).casefold()


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return (cut or text[:limit]).rstrip(" ,;:")


def clean_name(name: Any) -> str:
    """A display name: trimmed of quotes and markup, at most MAX_NAME_CHARS."""
    if not isinstance(name, (str, int, float)):
        return ""
    text = " ".join(str(name).split()).strip(" \t\"'`*_#[](){}<>:;,.")
    if not any(ch.isalnum() for ch in text):
        return ""
    return _clip(text, MAX_NAME_CHARS)


def _stem(term: str) -> str:
    if len(term) > 4 and term.endswith("ies"):
        return term[:-3] + "y"
    if len(term) > 3 and term.endswith("s") and not term.endswith("ss"):
        return term[:-1]
    return term


def query_terms(text: str) -> List[str]:
    """Content words of ``text``, case-folded and lightly stemmed, in order."""
    seen: Dict[str, None] = {}
    for raw in _TERM_RE.findall(str(text).casefold()):
        if raw in _STOPWORDS or (len(raw) < 2 and not raw.isdigit()):
            continue
        seen.setdefault(_stem(raw), None)
    return list(seen)


def _term_set(text: str) -> Set[str]:
    return set(query_terms(text))


# --- Extraction parsing ------------------------------------------------------


@dataclass
class Extraction:
    """Entities and relations of one chunk, cleaned and deduplicated.

    ``entities`` maps normalized name -> {name, type, description};
    ``relations`` maps (normalized source, normalized target) ->
    {description, keywords (list), weight}.
    """

    entities: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    relations: Dict[Tuple[str, str], Dict[str, Any]] = field(default_factory=dict)
    #: False when the answer held no JSON object at all (not merely an empty one).
    parsed: bool = True


def _json_candidates(text: str) -> Iterable[str]:
    for match in _FENCE_RE.finditer(text):
        yield match.group(1).strip()
    yield text.strip()
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        yield text[start : end + 1]


def _load_payload(text: str) -> Dict[str, Any]:
    for candidate in _json_candidates(text):
        if not candidate:
            continue
        try:
            data = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(data, dict):
            return data
        if isinstance(data, list):
            return {"entities": data}
    return {}


def _first(item: Dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in item and item[key] not in (None, ""):
            return item[key]
    return None


def _keywords(value: Any) -> List[str]:
    if isinstance(value, (list, tuple)):
        parts = [str(v) for v in value if isinstance(v, (str, int, float))]
    elif isinstance(value, str):
        parts = re.split(r"[,;|\n]", value)
    else:
        parts = []
    out: List[str] = []
    for part in parts:
        word = _clip(part.strip(" \t\"'`*_#."), 40)
        if word and word.casefold() not in (w.casefold() for w in out):
            out.append(word)
    return out[:MAX_KEYWORDS]


def _weight(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1.0
    if math.isnan(number) or math.isinf(number):
        return 1.0
    return max(0.0, min(MAX_WEIGHT, number))


def _entity_type(value: Any) -> str:
    if not isinstance(value, str):
        return "concept"
    text = _clip(value.strip(" \t\"'`*_#").casefold(), MAX_TYPE_CHARS)
    return text or "concept"


def _join_descriptions(existing: str, new: str, limit: int) -> str:
    """Add ``new`` to ``existing`` unless already there; keep within ``limit``."""
    existing = existing.strip()
    new = new.strip()
    if not new or new.casefold() in existing.casefold():
        return existing
    if not existing:
        return _clip(new, limit)
    if len(existing) + 1 + len(new) > limit:
        return existing
    return f"{existing}\n{new}"


def parse_extraction(text: str) -> Extraction:
    """Read a model answer into an ``Extraction``; never raises.

    Tolerates thinking blocks, code fences, prose around the JSON, a bare
    list of entities, alternative key names and junk entries. Counts and name
    lengths are capped; relations to unlisted entities add those entities;
    self-relations are dropped.
    """
    result = Extraction()
    payload = _load_payload(clean_thinking_content(str(text or "")))
    if not payload:
        result.parsed = False
    raw_entities = payload.get("entities")
    raw_relations = payload.get("relations") or payload.get("relationships")

    def add_entity(name: str, type_: Any, description: Any) -> Optional[str]:
        key = normalize_name(name)
        desc = _clip(description, MAX_DESCRIPTION_CHARS) if description else ""
        if key in result.entities:
            entry = result.entities[key]
            entry["description"] = _join_descriptions(
                entry["description"], desc, MAX_MERGED_DESCRIPTION_CHARS
            )
            if entry["type"] == "concept" and type_:
                entry["type"] = _entity_type(type_)
            return key
        if len(result.entities) >= MAX_ENTITIES_PER_CHUNK:
            return None
        result.entities[key] = {
            "name": name,
            "type": _entity_type(type_),
            "description": desc,
        }
        return key

    if isinstance(raw_entities, list):
        for item in raw_entities:
            if isinstance(item, str):
                item = {"name": item}
            if not isinstance(item, dict):
                continue
            name = clean_name(_first(item, "name", "entity", "entity_name", "title"))
            if name:
                add_entity(
                    name,
                    _first(item, "type", "entity_type", "category"),
                    _first(item, "description", "entity_description", "summary"),
                )

    if isinstance(raw_relations, list):
        for item in raw_relations:
            if len(result.relations) >= MAX_RELATIONS_PER_CHUNK:
                break
            if not isinstance(item, dict):
                continue
            source = clean_name(
                _first(item, "source", "src", "from", "source_entity", "subject")
            )
            target = clean_name(
                _first(item, "target", "tgt", "to", "target_entity", "object")
            )
            if not source or not target:
                continue
            src_key = add_entity(source, None, None)
            tgt_key = add_entity(target, None, None)
            if src_key is None or tgt_key is None or src_key == tgt_key:
                continue
            description = _clip(
                _first(item, "description", "relation", "relationship") or "",
                MAX_DESCRIPTION_CHARS,
            )
            keywords = _keywords(_first(item, "keywords", "keyword", "type"))
            weight = _weight(_first(item, "weight", "strength", "score"))
            pair = (src_key, tgt_key)
            if pair not in result.relations and (tgt_key, src_key) in result.relations:
                pair = (tgt_key, src_key)
            if pair in result.relations:
                entry = result.relations[pair]
                entry["description"] = _join_descriptions(
                    entry["description"], description, MAX_MERGED_DESCRIPTION_CHARS
                )
                entry["keywords"] = _keywords(entry["keywords"] + keywords)
                entry["weight"] = max(entry["weight"], weight)
            else:
                result.relations[pair] = {
                    "description": description,
                    "keywords": keywords,
                    "weight": weight,
                }
    return result


async def extract_chunk(content: str, source_title: Optional[str] = None) -> Extraction:
    """Ask the transformation model for the entities and relations of a chunk."""
    system_prompt = Prompter(prompt_template="graph/extract").render(
        data={
            "max_entities": MAX_ENTITIES_PER_CHUNK,
            "max_relations": MAX_RELATIONS_PER_CHUNK,
            "source_title": (source_title or "")[:200],
        }
    )
    answer = await generate_text(
        system_prompt,
        content[:MAX_CHUNK_CHARS],
        "transformation",
        max_tokens=EXTRACTION_MAX_TOKENS,
    )
    extraction = parse_extraction(answer)
    if not extraction.parsed:
        # Counted as a failed passage, so it is read again by the next update.
        raise IncompleteGenerationError("The model's answer held no JSON object.")
    return extraction


# --- Records -----------------------------------------------------------------


def _notebook_rid(notebook_id: str) -> RecordID:
    value = (
        notebook_id
        if notebook_id.startswith("notebook:")
        else f"notebook:{notebook_id}"
    )
    return ensure_record_id(value)


def _build_rid(notebook: RecordID) -> RecordID:
    return RecordID("kg_build", str(notebook.id))


def _source_ref(value: str) -> str:
    value = str(value)
    return value if value.startswith("source:") else f"source:{value}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


async def _require_notebook(notebook_id: str) -> RecordID:
    try:
        rid = _notebook_rid(notebook_id)
    except Exception as e:
        raise NotFoundError(f"Notebook {notebook_id} not found") from e
    rows = await repo_query("SELECT VALUE id FROM $nb", {"nb": rid})
    if not rows:
        raise NotFoundError(f"Notebook {notebook_id} not found")
    return rid


async def _notebook_source_ids(notebook: RecordID) -> List[str]:
    rows = await repo_query(
        "SELECT VALUE in FROM reference WHERE out = $nb", {"nb": notebook}
    )
    return sorted({str(r) for r in rows if r})


async def _source_titles(source_ids: Iterable[str]) -> Dict[str, str]:
    ids = [ensure_record_id(s) for s in source_ids]
    if not ids:
        return {}
    rows = await repo_query(
        "SELECT id, title FROM source WHERE id IN $ids", {"ids": ids}
    )
    return {str(r["id"]): str(r.get("title") or "") for r in rows}


async def _notebook_chunks(notebook: RecordID) -> List[Dict[str, Any]]:
    source_ids = await _notebook_source_ids(notebook)
    if not source_ids:
        return []
    rows = await repo_query(
        "SELECT source, order, content FROM source_embedding "
        "WHERE source IN $sources ORDER BY source, order",
        {"sources": [ensure_record_id(s) for s in source_ids]},
    )
    seen: Set[Tuple[str, int]] = set()
    chunks = []
    for row in rows:
        key = (str(row.get("source")), int(row.get("order") or 0))
        content = str(row.get("content") or "")
        if key in seen or not content.strip():
            continue
        seen.add(key)
        chunks.append({"source": key[0], "order": key[1], "content": content})
    return chunks


def chunk_hash(source: str, order: int, content: str) -> str:
    digest = hashlib.sha1(f"{source}|{order}|{content}".encode("utf-8"))
    return digest.hexdigest()[:20]


async def _get_build(notebook: RecordID) -> Optional[Dict[str, Any]]:
    rows = await repo_query("SELECT * FROM $id", {"id": _build_rid(notebook)})
    return rows[0] if rows else None


async def _save_build(notebook: RecordID, **fields: Any) -> None:
    data = {"notebook": notebook, **fields}
    await repo_query(
        "UPSERT $id MERGE $data", {"id": _build_rid(notebook), "data": data}
    )


async def _counts(notebook: RecordID) -> Tuple[int, int]:
    rows = await repo_query(
        "RETURN [count(SELECT id FROM kg_entity WHERE notebook = $nb), "
        "count(SELECT id FROM kg_relation WHERE notebook = $nb)]",
        {"nb": notebook},
    )
    values: Any = rows
    if (
        isinstance(values, list)
        and len(values) == 2
        and all(isinstance(v, int) for v in values)
    ):
        return int(values[0]), int(values[1])
    if isinstance(values, list) and values and isinstance(values[0], list):
        return int(values[0][0]), int(values[0][1])
    return 0, 0


# --- Writing one chunk --------------------------------------------------------


async def store_extraction(
    notebook: RecordID, source_id: str, order: int, extraction: Extraction
) -> None:
    """Merge one chunk's extraction into the graph in one transaction.

    Earlier mentions of this chunk are replaced, so re-reading a chunk whose
    text changed does not leave stale links.
    """
    source = ensure_record_id(source_id)
    params: Dict[str, Any] = {"nb": notebook, "src": source, "ord": order}
    statements = [
        "DELETE kg_mention WHERE notebook = $nb AND out = $src AND chunk_order = $ord;"
    ]
    if extraction.entities:
        names = list(extraction.entities)
        existing_rows = await repo_query(
            "SELECT id, normalized, type, description FROM kg_entity "
            "WHERE notebook = $nb AND normalized IN $names",
            {"nb": notebook, "names": names},
        )
        existing = {str(r["normalized"]): r for r in existing_rows}
        ids: Dict[str, RecordID] = {}
        for i, (key, entity) in enumerate(extraction.entities.items()):
            found = existing.get(key)
            if found:
                rid = ensure_record_id(str(found["id"]))
                ids[key] = rid
                params[f"e{i}"] = rid
                params[f"d{i}"] = _join_descriptions(
                    str(found.get("description") or ""),
                    entity["description"],
                    MAX_MERGED_DESCRIPTION_CHARS,
                )
                old_type = str(found.get("type") or "concept")
                params[f"t{i}"] = entity["type"] if old_type == "concept" else old_type
                statements.append(
                    f"UPDATE $e{i} SET description = $d{i}, type = $t{i}, "
                    "mention_count += 1;"
                )
            else:
                rid = RecordID("kg_entity", uuid.uuid4().hex)
                ids[key] = rid
                params[f"e{i}"] = rid
                params[f"c{i}"] = {
                    "notebook": notebook,
                    "name": entity["name"],
                    "normalized": key,
                    "type": entity["type"],
                    "description": entity["description"],
                    "mention_count": 1,
                }
                statements.append(f"CREATE $e{i} CONTENT $c{i};")
            statements.append(
                f"RELATE $e{i}->kg_mention->$src "
                "CONTENT { notebook: $nb, chunk_order: $ord };"
            )

        if extraction.relations:
            id_list = list(ids.values())
            rel_rows = await repo_query(
                "SELECT id, in, out, description, keywords, weight FROM kg_relation "
                "WHERE notebook = $nb AND in.id IN $ids AND out.id IN $ids",
                {"nb": notebook, "ids": id_list},
            )
            by_pair = {(str(r["in"]), str(r["out"])): r for r in rel_rows}
            for j, ((src_key, tgt_key), rel) in enumerate(extraction.relations.items()):
                a, b = ids[src_key], ids[tgt_key]
                found = by_pair.get((str(a), str(b))) or by_pair.get((str(b), str(a)))
                if found:
                    params[f"r{j}"] = ensure_record_id(str(found["id"]))
                    params[f"rd{j}"] = _join_descriptions(
                        str(found.get("description") or ""),
                        rel["description"],
                        MAX_MERGED_DESCRIPTION_CHARS,
                    )
                    params[f"rk{j}"] = ", ".join(
                        _keywords(
                            _keywords(str(found.get("keywords") or ""))
                            + rel["keywords"]
                        )
                    )
                    params[f"rw{j}"] = min(
                        MAX_MERGED_WEIGHT,
                        float(found.get("weight") or 0.0) + rel["weight"],
                    )
                    statements.append(
                        f"UPDATE $r{j} SET description = $rd{j}, keywords = $rk{j}, "
                        f"weight = $rw{j};"
                    )
                else:
                    params[f"ra{j}"] = a
                    params[f"rb{j}"] = b
                    params[f"rc{j}"] = {
                        "notebook": notebook,
                        "description": rel["description"],
                        "keywords": ", ".join(rel["keywords"]),
                        "weight": rel["weight"],
                    }
                    statements.append(
                        f"RELATE $ra{j}->kg_relation->$rb{j} CONTENT $rc{j};"
                    )

    query = "BEGIN TRANSACTION;\n" + "\n".join(statements) + "\nCOMMIT TRANSACTION;"
    await repo_query(query, params)


async def _finish_counts(notebook: RecordID) -> None:
    """Recount mentions and drop entities nothing mentions any more."""
    await repo_query(
        "UPDATE kg_entity SET mention_count = count(->kg_mention) WHERE notebook = $nb;"
        "DELETE kg_entity WHERE notebook = $nb AND mention_count = 0;",
        {"nb": notebook},
    )


async def _embed_entities(notebook: RecordID) -> int:
    """Embed entities that have no vector yet; skipped without a model."""
    try:
        from open_notebook.ai.models import model_manager
        from open_notebook.utils.embedding import generate_embeddings

        if not await model_manager.get_embedding_model():
            return 0
        rows = await repo_query(
            "SELECT id, name, description FROM kg_entity "
            "WHERE notebook = $nb AND embedding IS NONE LIMIT $limit",
            {"nb": notebook, "limit": MAX_EMBEDDINGS_PER_RUN},
        )
        if not rows:
            return 0
        texts = [
            f"{r.get('name')}: {r.get('description') or ''}"[:1000].strip()
            for r in rows
        ]
        vectors = await generate_embeddings(texts)
        for start in range(0, len(rows), 50):
            params: Dict[str, Any] = {}
            statements = []
            for i, (row, vector) in enumerate(
                zip(rows[start : start + 50], vectors[start : start + 50])
            ):
                params[f"i{i}"] = ensure_record_id(str(row["id"]))
                params[f"v{i}"] = vector
                statements.append(f"UPDATE $i{i} SET embedding = $v{i};")
            await repo_query("\n".join(statements), params)
        return len(rows)
    except Exception as e:
        logger.warning(f"Knowledge graph: entity embeddings skipped ({e})")
        return 0


# --- Build -------------------------------------------------------------------


async def prepare_build(
    notebook_id: str, rebuild: bool = False, created_by: Optional[str] = None
) -> str:
    """Record a queued build for the notebook and return its run id.

    With ``rebuild`` the notebook's graph is cleared first. A newer run makes
    an older one stop at its next progress check.
    """
    notebook = await _require_notebook(notebook_id)
    if rebuild:
        await _clear_graph_rows(notebook)
    run_id = uuid.uuid4().hex
    fields: Dict[str, Any] = {
        "status": "queued",
        "run_id": run_id,
        "processed": 0,
        "total": 0,
        "error": None,
        "command_id": None,
        "created_by": created_by,
        "queued_at": _now(),
    }
    if rebuild:
        fields["done"] = []
    await _save_build(notebook, **fields)
    return run_id


async def record_command(notebook_id: str, run_id: str, command_id: str) -> None:
    notebook = _notebook_rid(notebook_id)
    build = await _get_build(notebook)
    if build and build.get("run_id") == run_id:
        await _save_build(notebook, command_id=command_id)


async def mark_build_failed(
    notebook_id: str, run_id: Optional[str], error: str
) -> None:
    """Record a failed run, unless a newer run has replaced it."""
    try:
        notebook = _notebook_rid(notebook_id)
        build = await _get_build(notebook)
        if build is None or (run_id and build.get("run_id") != run_id):
            return
        await _save_build(notebook, status="failed", error=error[:500], finished=_now())
    except Exception as e:  # never mask the original failure
        logger.warning(f"Knowledge graph: could not record failure ({e})")


async def _still_current(notebook: RecordID, run_id: Optional[str]) -> bool:
    if not run_id:
        return True
    build = await _get_build(notebook)
    return build is not None and build.get("run_id") == run_id


async def build_graph(
    notebook_id: str,
    rebuild: bool = False,
    run_id: Optional[str] = None,
    max_chunks: int = MAX_CHUNKS_PER_RUN,
) -> Dict[str, Any]:
    """Extract entities and relations from the notebook's unread chunks.

    Returns the final status dict. Raises ``NotFoundError`` for an unknown
    notebook, ``ConfigurationError`` when no transformation model is set up,
    and the last model error when every chunk of the run failed.
    """
    notebook = await _require_notebook(notebook_id)
    if rebuild:
        await _clear_graph_rows(notebook)
        await _save_build(notebook, done=[])
    if not await _still_current(notebook, run_id):
        return {"status": "cancelled"}

    build = await _get_build(notebook) or {}
    chunks = await _notebook_chunks(notebook)
    hashes = {chunk_hash(c["source"], c["order"], c["content"]) for c in chunks}
    done: Set[str] = {h for h in (build.get("done") or []) if h in hashes}
    pending = [
        c
        for c in chunks
        if chunk_hash(c["source"], c["order"], c["content"]) not in done
    ]
    batch = pending[: max(0, max_chunks)]
    titles = await _source_titles({c["source"] for c in batch})
    started = _now()
    await _save_build(
        notebook,
        status="running",
        run_id=run_id or build.get("run_id"),
        processed=0,
        total=len(batch),
        remaining=len(pending) - len(batch),
        failed_chunks=0,
        error=None,
        started=started,
        finished=None,
        done=sorted(done),
    )

    failures = 0
    last_error: Optional[Exception] = None
    for index, chunk in enumerate(batch):
        if index and index % PROGRESS_EVERY == 0:
            if not await _still_current(notebook, run_id):
                logger.info(f"Knowledge graph build for {notebook} replaced; stopping")
                return {"status": "cancelled"}
            await _save_build(
                notebook, processed=index, failed_chunks=failures, done=sorted(done)
            )
        try:
            with usage_scope(
                feature="knowledge_graph",
                notebook_id=str(notebook),
                source_id=chunk["source"],
            ):
                extraction = await extract_chunk(
                    chunk["content"], titles.get(chunk["source"])
                )
            await store_extraction(
                notebook, chunk["source"], chunk["order"], extraction
            )
            done.add(chunk_hash(chunk["source"], chunk["order"], chunk["content"]))
        except (ConfigurationError, QuotaExceededError, NotFoundError):
            await _save_build(notebook, processed=index, done=sorted(done))
            raise
        except Exception as e:
            failures += 1
            last_error = e
            kind = (
                "too long"
                if isinstance(e, ContextLengthExceededError)
                else type(e).__name__
            )
            logger.warning(
                f"Knowledge graph: chunk {chunk['order']} of {chunk['source']} "
                f"skipped ({kind}: {e})"
            )

    if not await _still_current(notebook, run_id):
        return {"status": "cancelled"}
    await _save_build(notebook, processed=len(batch), done=sorted(done))
    if batch and failures == len(batch) and last_error is not None:
        if isinstance(last_error, OpenNotebookError):
            raise last_error
        raise RuntimeError(f"Every passage failed: {last_error}") from last_error

    await _finish_counts(notebook)
    await _embed_entities(notebook)
    entities, relations = await _counts(notebook)
    await _save_build(
        notebook,
        status="completed",
        processed=len(batch),
        failed_chunks=failures,
        entities=entities,
        relations=relations,
        error=(
            f"{failures} of {len(batch)} passages could not be read"
            if failures
            else None
        ),
        finished=_now(),
    )
    return await graph_status(str(notebook))


# --- Clearing ----------------------------------------------------------------


async def _clear_graph_rows(notebook: RecordID) -> None:
    await repo_query(
        "DELETE kg_mention WHERE notebook = $nb;"
        "DELETE kg_relation WHERE notebook = $nb;"
        "DELETE kg_entity WHERE notebook = $nb;",
        {"nb": notebook},
    )


async def clear_graph(notebook_id: str) -> None:
    """Delete the notebook's graph and build state (stops a running build)."""
    notebook = await _require_notebook(notebook_id)
    await _clear_graph_rows(notebook)
    await repo_query("DELETE $id", {"id": _build_rid(notebook)})


# --- Status and view ---------------------------------------------------------


async def graph_status(notebook_id: str) -> Dict[str, Any]:
    notebook = await _require_notebook(notebook_id)
    build = await _get_build(notebook) or {}
    entities, relations = await _counts(notebook)
    source_ids = await _notebook_source_ids(notebook)
    chunks_total = 0
    if source_ids:
        rows = await repo_query(
            "SELECT count() AS n FROM source_embedding WHERE source IN $s GROUP ALL",
            {"s": [ensure_record_id(s) for s in source_ids]},
        )
        chunks_total = int(rows[0]["n"]) if rows else 0
    done = build.get("done") or []
    return {
        "notebook_id": str(notebook),
        "status": build.get("status") or "none",
        "processed": int(build.get("processed") or 0),
        "total": int(build.get("total") or 0),
        "remaining": int(build.get("remaining") or 0),
        "failed_chunks": int(build.get("failed_chunks") or 0),
        "entities": entities,
        "relations": relations,
        "chunks_total": chunks_total,
        "chunks_done": min(len(done), chunks_total),
        "error": build.get("error"),
        "command_id": build.get("command_id"),
        "created_by": build.get("created_by"),
        "started": _iso(build.get("started")),
        "finished": _iso(build.get("finished")),
        "updated": _iso(build.get("updated")),
    }


async def graph_view(notebook_id: str, limit_entities: int = 200) -> Dict[str, Any]:
    """The most-mentioned entities and the relations among them."""
    notebook = await _require_notebook(notebook_id)
    limit = max(1, min(int(limit_entities), 1000))
    rows = await repo_query(
        "SELECT id, name, type, description, mention_count FROM kg_entity "
        "WHERE notebook = $nb ORDER BY mention_count DESC, name ASC LIMIT $limit",
        {"nb": notebook, "limit": limit},
    )
    nodes = [
        {
            "id": str(r["id"]),
            "name": str(r.get("name") or ""),
            "type": str(r.get("type") or "concept"),
            "description": str(r.get("description") or ""),
            "mention_count": int(r.get("mention_count") or 0),
        }
        for r in rows
    ]
    edges: List[Dict[str, Any]] = []
    if nodes:
        ids = [ensure_record_id(str(n["id"])) for n in nodes]
        rel_rows = await repo_query(
            "SELECT id, in, out, description, keywords, weight FROM kg_relation "
            "WHERE notebook = $nb AND in.id IN $ids AND out.id IN $ids "
            "ORDER BY weight DESC LIMIT $limit",
            {"nb": notebook, "ids": ids, "limit": limit * 4},
        )
        edges = [
            {
                "id": str(r["id"]),
                "source": str(r["in"]),
                "target": str(r["out"]),
                "description": str(r.get("description") or ""),
                "keywords": str(r.get("keywords") or ""),
                "weight": float(r.get("weight") or 0.0),
            }
            for r in rel_rows
        ]
    entities, relations = await _counts(notebook)
    return {
        "nodes": nodes,
        "edges": edges,
        "total_entities": entities,
        "total_relations": relations,
    }


# --- Retrieval ---------------------------------------------------------------

#: An entity whose name-or-description match is below this is ignored.
MIN_ENTITY_SCORE = 0.2
MIN_RELATION_SCORE = 0.15
LOCAL_ENTITIES = 15
GLOBAL_RELATIONS = 10
NEIGHBOURS_PER_ENTITY = 5
NEIGHBOUR_FACTOR = 0.3
GLOBAL_FACTOR = 0.6


def score_entity(entity: Dict[str, Any], terms: Set[str], question_norm: str) -> float:
    """0..1: how well an entity's name (mostly) and description match a query."""
    name_norm = str(entity.get("normalized") or normalize_name(entity.get("name", "")))
    name_terms = _term_set(name_norm)
    score = 0.0
    if name_terms:
        overlap = len(name_terms & terms) / len(name_terms)
        score = 0.9 * overlap
        if overlap == 1.0 and re.search(
            r"(?<!\w)" + re.escape(name_norm) + r"(?!\w)", question_norm
        ):
            score = 1.0
    if terms:
        desc_terms = _term_set(str(entity.get("description") or ""))
        score += 0.3 * len(desc_terms & terms) / len(terms)
    return min(1.0, score)


def score_relation(relation: Dict[str, Any], terms: Set[str]) -> float:
    """0..1: a relation's keyword/description match, nudged by its weight."""
    if not terms:
        return 0.0
    keyword_terms = _term_set(str(relation.get("keywords") or ""))
    desc_terms = _term_set(str(relation.get("description") or "")) - keyword_terms
    match = (len(keyword_terms & terms) + 0.5 * len(desc_terms & terms)) / len(terms)
    weight = min(float(relation.get("weight") or 0.0), MAX_WEIGHT)
    return min(1.0, match) * (0.75 + 0.25 * weight / MAX_WEIGHT)


async def _load_entities(notebook: RecordID) -> List[Dict[str, Any]]:
    return await repo_query(
        "SELECT id, name, normalized, type, description, mention_count, "
        "embedding IS NOT NONE AS has_embedding FROM kg_entity "
        "WHERE notebook = $nb ORDER BY mention_count DESC LIMIT $limit",
        {"nb": notebook, "limit": MAX_ENTITIES_SCANNED},
    )


async def _load_relations(notebook: RecordID) -> List[Dict[str, Any]]:
    return await repo_query(
        "SELECT id, in, out, description, keywords, weight FROM kg_relation "
        "WHERE notebook = $nb ORDER BY weight DESC LIMIT $limit",
        {"nb": notebook, "limit": MAX_RELATIONS_SCANNED},
    )


async def _vector_entity_scores(notebook: RecordID, question: str) -> Dict[str, float]:
    """Cosine matches of the question to entity embeddings; {} when unavailable."""
    try:
        from open_notebook.ai.models import model_manager

        model = await model_manager.get_embedding_model()
        if not model:
            return {}
        vectors = await model.aembed([question])
        if not vectors:
            return {}
        rows = await repo_query(
            "SELECT id, vector::similarity::cosine(embedding, $q) AS sim FROM kg_entity "
            "WHERE notebook = $nb AND embedding IS NOT NONE ORDER BY sim DESC LIMIT 20",
            {"nb": notebook, "q": vectors[0]},
        )
    except Exception as e:
        logger.debug(f"Knowledge graph: vector entity match skipped ({e})")
        return {}
    scores = {}
    for row in rows:
        sim = float(row.get("sim") or 0.0)
        value = max(0.0, min(1.0, (sim - 0.35) / 0.5))
        if value > 0:
            scores[str(row["id"])] = value
    return scores


@dataclass
class _Match:
    entities: Dict[str, Dict[str, Any]]
    entity_scores: Dict[str, float]
    relations: List[Dict[str, Any]]
    relation_scores: Dict[str, float]


async def _match(question: str, notebook: RecordID) -> _Match:
    terms = set(query_terms(question))
    question_norm = normalize_name(question)
    entity_rows = await _load_entities(notebook)
    entities = {str(r["id"]): r for r in entity_rows}
    entity_scores: Dict[str, float] = {}
    for eid, row in entities.items():
        score = score_entity(row, terms, question_norm)
        if score >= MIN_ENTITY_SCORE:
            entity_scores[eid] = score
    if any(r.get("has_embedding") for r in entity_rows):
        for eid, score in (await _vector_entity_scores(notebook, question)).items():
            if eid in entities:
                entity_scores[eid] = max(entity_scores.get(eid, 0.0), score)

    relations = await _load_relations(notebook) if entities else []
    relation_scores: Dict[str, float] = {}
    for rel in relations:
        score = score_relation(rel, terms)
        if score >= MIN_RELATION_SCORE:
            relation_scores[str(rel["id"])] = score
    return _Match(entities, entity_scores, relations, relation_scores)


def _specificity(mention_count: int) -> float:
    """Entities mentioned everywhere point at any chunk; damp them a little."""
    return 1.0 / (1.0 + 0.15 * math.log1p(max(0, mention_count)))


async def graph_retrieve(
    question: str,
    notebook_id: str,
    source_ids: Optional[List[str]],
    top_k: int,
) -> List[Dict[str, Any]]:
    """Chunks reached through the notebook's knowledge graph, best first.

    Local mode: entities matching the question (name, description, embedding)
    and their direct neighbours lead to the chunks that mention them. Global
    mode: relations whose keywords/descriptions match lead to the chunks that
    mention their endpoints. A chunk's score adds up every path to it and is
    mapped to 0..1. ``source_ids`` limits results to those sources. Returns
    [] when the notebook has no graph or nothing matches.
    """
    if top_k <= 0 or not question.strip():
        return []
    notebook = await _require_notebook(notebook_id)
    match = await _match(question, notebook)
    if not match.entity_scores and not match.relation_scores:
        return []

    weights: Dict[str, float] = {}  # entity id -> contribution per mention

    def add(eid: str, value: float) -> None:
        if eid in match.entities and value > 0:
            weights[eid] = weights.get(eid, 0.0) + value

    top_entities = sorted(match.entity_scores.items(), key=lambda kv: -kv[1])[
        :LOCAL_ENTITIES
    ]
    top_set = {eid for eid, _ in top_entities}
    neighbours: Dict[str, List[Tuple[str, float]]] = {}
    for rel in match.relations:
        a, b = str(rel["in"]), str(rel["out"])
        factor = (
            0.75 + 0.25 * min(float(rel.get("weight") or 0.0), MAX_WEIGHT) / MAX_WEIGHT
        )
        if a in top_set:
            neighbours.setdefault(a, []).append((b, factor))
        if b in top_set:
            neighbours.setdefault(b, []).append((a, factor))
    for eid, score in top_entities:
        add(eid, score)
        ranked = sorted(neighbours.get(eid, []), key=lambda kv: -kv[1])
        for other, factor in ranked[:NEIGHBOURS_PER_ENTITY]:
            if other not in top_set:
                add(other, NEIGHBOUR_FACTOR * score * factor)

    relations_by_id = {str(r["id"]): r for r in match.relations}
    top_relations = sorted(match.relation_scores.items(), key=lambda kv: -kv[1])[
        :GLOBAL_RELATIONS
    ]
    for rid, score in top_relations:
        rel = relations_by_id[rid]
        add(str(rel["in"]), GLOBAL_FACTOR * score)
        add(str(rel["out"]), GLOBAL_FACTOR * score)

    if not weights:
        return []
    mention_rows = await repo_query(
        "SELECT in, out, chunk_order FROM kg_mention "
        "WHERE notebook = $nb AND in.id IN $ids",
        {"nb": notebook, "ids": [ensure_record_id(e) for e in weights]},
    )
    allowed = set(await _notebook_source_ids(notebook))
    if source_ids is not None:
        allowed &= {_source_ref(s) for s in source_ids}
    chunk_scores: Dict[Tuple[str, int], float] = {}
    for row in mention_rows:
        source = str(row["out"])
        if source not in allowed:
            continue
        eid = str(row["in"])
        entity = match.entities.get(eid, {})
        value = weights.get(eid, 0.0) * _specificity(
            int(entity.get("mention_count") or 0)
        )
        key = (source, int(row.get("chunk_order") or 0))
        chunk_scores[key] = chunk_scores.get(key, 0.0) + value
    if not chunk_scores:
        return []

    ranked_chunks = sorted(chunk_scores.items(), key=lambda kv: (-kv[1], kv[0]))[
        : top_k * 3
    ]
    sources = sorted({key[0] for key, _ in ranked_chunks})
    orders = sorted({key[1] for key, _ in ranked_chunks})
    rows = await repo_query(
        "SELECT source, order, content FROM source_embedding "
        "WHERE source IN $sources AND order IN $orders",
        {"sources": [ensure_record_id(s) for s in sources], "orders": orders},
    )
    contents: Dict[Tuple[str, int], str] = {}
    for row in rows:
        key = (str(row["source"]), int(row.get("order") or 0))
        contents.setdefault(key, str(row.get("content") or ""))
    titles = await _source_titles(sources)

    passages: List[Dict[str, Any]] = []
    for (source, order), raw in ranked_chunks:
        content = contents.get((source, order))
        if not content:
            continue
        passages.append(
            {
                "ref_id": source,
                "title": titles.get(source, ""),
                "content": content,
                "score": round(1.0 - math.exp(-raw), 4),
                "origin": "graph",
                "chunk_order": order,
                "start": None,
                "end": None,
                "timestamp": None,
                "url": None,
            }
        )
        if len(passages) >= top_k:
            break
    return passages


def _fact_text(text: str, limit: int = 300) -> str:
    return _clip(text.replace("\n", "; "), limit)


async def graph_facts(question: str, notebook_id: str, limit: int = 10) -> List[str]:
    """Short relation lines for the prompt: "A —[keywords]→ B: description".

    Relations rank by their own match plus how well their endpoints match;
    when fewer relations qualify, the best-matching entities fill in as
    "Name (type): description".
    """
    if limit <= 0 or not question.strip():
        return []
    notebook = await _require_notebook(notebook_id)
    match = await _match(question, notebook)
    if not match.entity_scores and not match.relation_scores:
        return []

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for rel in match.relations:
        a, b = str(rel["in"]), str(rel["out"])
        score = match.relation_scores.get(str(rel["id"]), 0.0) + 0.5 * (
            match.entity_scores.get(a, 0.0) + match.entity_scores.get(b, 0.0)
        )
        if score >= MIN_RELATION_SCORE and a in match.entities and b in match.entities:
            scored.append((score, rel))
    scored.sort(key=lambda item: -item[0])

    facts: List[str] = []
    covered: Set[str] = set()
    for _, rel in scored[:limit]:
        a_entity = match.entities[str(rel["in"])]
        b_entity = match.entities[str(rel["out"])]
        keywords = str(rel.get("keywords") or "").strip() or "related to"
        line = f"{a_entity.get('name')} —[{keywords}]→ {b_entity.get('name')}"
        description = str(rel.get("description") or "").strip()
        if description:
            line += f": {description}"
        facts.append(_fact_text(line))
        covered.update({str(rel["in"]), str(rel["out"])})

    for eid, _ in sorted(match.entity_scores.items(), key=lambda kv: -kv[1]):
        if len(facts) >= limit:
            break
        if eid in covered:
            continue
        entity = match.entities[eid]
        description = str(entity.get("description") or "").strip()
        if not description:
            continue
        facts.append(
            _fact_text(f"{entity.get('name')} ({entity.get('type')}): {description}")
        )
    return facts
