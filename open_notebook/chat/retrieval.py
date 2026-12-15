"""Passage retrieval for chat: hybrid vector + full-text search (ADR-031).

A notebook chat used to send whole sources. When they do not fit (or the
notebook asks for it), the chat retrieves passages instead:

1. Vector search ranks source chunks and notes by cosine similarity to the
   question; full-text search (BM25) ranks them by the question and by its
   distinctive words. Both are scoped to the sources and notes in context.
2. The two rankings are fused by reciprocal rank fusion (`fusion.rrf_fuse`),
   the same code Library Chat uses.
3. An optional reranker re-scores the best candidates.
4. Each passage gets a 0..1 relevance score (the reranker's, else its cosine
   similarity); passages under the similarity threshold are dropped and the
   best `top_k` are kept.

Every step is recorded, so the chat can show what was retrieved and why.
"""

import asyncio
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from loguru import logger
from pydantic import BaseModel, Field

from open_notebook.chat.fusion import rrf_fuse
from open_notebook.chat.settings import LOW_RELEVANCE_SCORE
from open_notebook.database.repository import ensure_record_id, repo_query

# How many candidates each ranker contributes before fusion and reranking.
CANDIDATES_PER_RANKER = 40
# How many fused candidates the reranker sees.
RERANK_CANDIDATES = 30
MAX_KEYWORDS = 6
PASSAGE_CHARS = 2400

_WORD_RE = re.compile(r"\w{3,}", re.UNICODE)
_STOPWORDS = frozenset(
    "what when where which while whom whose with about does that this these those "
    "have from they them their there were will would could should into than then "
    "your yours mine ours been being between both each more most other some such "
    "only over under again further once here also just tell explain describe".split()
)


def question_keywords(question: str, limit: int = MAX_KEYWORDS) -> List[str]:
    """Up to `limit` distinctive words of a question, longest first."""
    words = {w for w in _WORD_RE.findall(question.lower()) if len(w) >= 4}
    return sorted(words - _STOPWORDS, key=lambda w: (-len(w), w))[:limit]


class RetrievalStep(BaseModel):
    kind: str
    detail: str


class RetrievalResult(BaseModel):
    mode: str
    passages: List[Dict[str, Any]] = Field(default_factory=list)
    steps: List[RetrievalStep] = Field(default_factory=list)
    low_relevance: bool = False
    # False when no embedding model scored the passages: their scores are only
    # relative to each other, so the threshold and warning do not apply.
    absolute_scores: bool = True

    def meta(self, threshold: str, top_k: int) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "steps": [s.model_dump() for s in self.steps],
            "low_relevance": self.low_relevance,
            "threshold": threshold,
            "top_k": top_k,
        }


async def _embed_question(question: str) -> Optional[List[float]]:
    """The question's embedding, or None when no embedding model is set."""
    try:
        from open_notebook.ai.models import model_manager
        from open_notebook.observability.context import usage_scope
        from open_notebook.utils.embedding import generate_embedding

        if await model_manager.get_embedding_model() is None:
            return None
        with usage_scope(feature="chat"):
            return await generate_embedding(question)
    except Exception as e:
        # Local-only refusal, provider outage: full-text search still works.
        logger.info(f"Chat retrieval: question not embedded ({e})")
        return None


async def notebook_sources_and_notes(
    notebook_ids: Sequence[str],
) -> Tuple[List[str], List[str]]:
    """Every source and note of the given notebooks."""
    ids = [ensure_record_id(n) for n in notebook_ids]
    sources = await repo_query(
        "SELECT VALUE in FROM reference WHERE out INSIDE $ids", {"ids": ids}
    )
    notes = await repo_query(
        "SELECT VALUE in FROM artifact WHERE out INSIDE $ids", {"ids": ids}
    )
    return (
        list(dict.fromkeys(str(s) for s in sources or [])),
        list(dict.fromkeys(str(n) for n in notes or [])),
    )


def _rids(ids: Iterable[str]) -> List[Any]:
    return [ensure_record_id(i) for i in ids]


async def _vector_candidates(
    embedding: List[float], source_ids: List[str], note_ids: List[str], limit: int
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if source_ids:
        rows += await repo_query(
            """
            SELECT id, source, order, content,
                vector::similarity::cosine(embedding, $q) AS similarity
            FROM source_embedding
            WHERE source INSIDE $sources AND embedding != NONE
                AND array::len(embedding) = array::len($q)
            ORDER BY similarity DESC LIMIT $limit
            """,
            {"q": embedding, "sources": _rids(source_ids), "limit": limit},
        )
    if note_ids:
        notes = await repo_query(
            """
            SELECT id, title, content,
                vector::similarity::cosine(embedding, $q) AS similarity
            FROM note
            WHERE id INSIDE $notes AND embedding != NONE
                AND array::len(embedding) = array::len($q)
            ORDER BY similarity DESC LIMIT $limit
            """,
            {"q": embedding, "notes": _rids(note_ids), "limit": limit},
        )
        rows += [{**n, "note": True} for n in notes]
    rows.sort(key=lambda r: -float(r.get("similarity") or 0.0))
    return rows[:limit]


async def _text_candidates(
    question: str, source_ids: List[str], note_ids: List[str], limit: int
) -> Tuple[List[Dict[str, Any]], int]:
    """Chunks and notes matching the question or its keywords, best first.

    Full-text search needs every term of a query to match, which a question in
    natural language rarely does: the question is searched as written, then
    each distinctive word, and BM25 scores add up (the whole question counts
    double). Returns the rows and the number of queries run.
    """
    scores: Dict[str, float] = {}
    rows_by_id: Dict[str, Dict[str, Any]] = {}
    queries = [question, *question_keywords(question)]
    for position, query in enumerate(queries):
        weight = 2.0 if position == 0 else 1.0
        found: List[Dict[str, Any]] = []
        try:
            if source_ids:
                found += await repo_query(
                    """
                    SELECT id, source, order, content, search::score(1) AS relevance
                    FROM source_embedding
                    WHERE content @1@ $query AND source INSIDE $sources
                    ORDER BY relevance DESC LIMIT $limit
                    """,
                    {"query": query, "sources": _rids(source_ids), "limit": limit},
                )
            if note_ids:
                notes = await repo_query(
                    """
                    SELECT id, title, content, search::score(1) AS relevance
                    FROM note
                    WHERE content @1@ $query AND id INSIDE $notes
                    ORDER BY relevance DESC LIMIT $limit
                    """,
                    {"query": query, "notes": _rids(note_ids), "limit": limit},
                )
                found += [{**n, "note": True} for n in notes]
        except Exception as e:
            logger.warning(f"Chat retrieval: text search failed for {query!r} ({e})")
            continue
        for row in found:
            key = str(row["id"])
            scores[key] = scores.get(key, 0.0) + weight * float(
                row.get("relevance") or 0.0
            )
            rows_by_id.setdefault(key, row)
    ranked = sorted(scores, key=lambda k: (-scores[k], k))[:limit]
    return [{**rows_by_id[k], "text_score": scores[k]} for k in ranked], len(queries)


async def _similarities(
    embedding: List[float], ids: List[str]
) -> Dict[str, Optional[float]]:
    """Cosine similarity of rows only full-text search found."""
    if not ids:
        return {}
    rows = await repo_query(
        """
        SELECT id, vector::similarity::cosine(embedding, $q) AS similarity
        FROM $ids WHERE embedding != NONE AND array::len(embedding) = array::len($q)
        """,
        {"q": embedding, "ids": _rids(ids)},
    )
    return {str(r["id"]): r.get("similarity") for r in rows or []}


async def _titles(source_ids: List[str], note_ids: List[str]) -> Dict[str, str]:
    titles: Dict[str, str] = {}
    for ids in (source_ids, note_ids):
        if ids:
            rows = await repo_query(
                "SELECT id, title FROM $ids", {"ids": _rids(list(dict.fromkeys(ids)))}
            )
            titles.update({str(r["id"]): str(r.get("title") or "") for r in rows})
    return titles


async def _offsets(passages: List[Dict[str, Any]]) -> None:
    """Place each source passage in its source's full text (in place)."""
    source_ids = list(
        dict.fromkeys(
            p["ref_id"] for p in passages if p["ref_id"].startswith("source:")
        )
    )
    if not source_ids:
        return
    rows = await repo_query(
        "SELECT id, full_text FROM source WHERE id INSIDE $ids",
        {"ids": _rids(source_ids)},
    )
    texts = {str(r["id"]): str(r.get("full_text") or "") for r in rows}
    for passage in passages:
        text = texts.get(passage["ref_id"])
        if not text:
            continue
        content = passage["content"]
        start = text.find(content)
        if start < 0 and len(content) > 80:
            start = text.find(content[:80])
        if start >= 0:
            passage["start"] = start
            passage["end"] = start + len(content)


async def _timestamps(passages: List[Dict[str, Any]]) -> None:
    """Timestamps of passages from transcribed audio/video (in place)."""
    try:
        from open_notebook.chat.media import segments_for_passages
    except Exception:  # pragma: no cover - optional module
        return
    by_source: Dict[str, List[Dict[str, Any]]] = {}
    for passage in passages:
        if passage["ref_id"].startswith("source:"):
            by_source.setdefault(passage["ref_id"], []).append(passage)
    for source_id, items in by_source.items():
        found = await segments_for_passages(source_id, [p["content"] for p in items])
        for passage, segment in zip(items, found):
            if segment is not None:
                passage["timestamp"] = float(segment["start"])
                passage["speaker"] = segment.get("speaker")


PASSAGE_FIELDS = (
    "ref_id",
    "chunk_id",
    "title",
    "content",
    "score",
    "origin",
    "chunk_order",
    "start",
    "end",
    "timestamp",
    "speaker",
    "url",
    "vector_score",
    "text_score",
    "rerank_score",
    "fused_score",
)


def blank_passage(**fields: Any) -> Dict[str, Any]:
    """A passage dict with every field present (see the chat contracts)."""
    passage: Dict[str, Any] = {field: None for field in PASSAGE_FIELDS}
    passage.update(ref_id="", title="", content="", score=0.0, origin="hybrid")
    passage.update({k: v for k, v in fields.items() if k in PASSAGE_FIELDS})
    return passage


def _passage(row: Dict[str, Any], titles: Dict[str, str]) -> Dict[str, Any]:
    is_note = bool(row.get("note"))
    ref_id = str(row["id"]) if is_note else str(row["source"])
    return blank_passage(
        ref_id=ref_id,
        chunk_id=None if is_note else str(row["id"]),
        title=titles.get(ref_id) or str(row.get("title") or ""),
        content=str(row.get("content") or "")[:PASSAGE_CHARS],
        chunk_order=None if is_note else row.get("order"),
    )


async def hybrid_retrieve(
    question: str,
    *,
    source_ids: Sequence[str],
    note_ids: Sequence[str] = (),
    top_k: int = 8,
    min_score: float = 0.0,
    rerank_mode: str = "off",
    extra_rankings: Optional[List[List[Dict[str, Any]]]] = None,
    extra_label: str = "graph",
) -> RetrievalResult:
    """Retrieve the best passages for `question` among the given items.

    `extra_rankings` are already-ranked passage lists (graph retrieval) fused
    in alongside the vector and text rankings.
    """
    steps: List[RetrievalStep] = []
    sources = list(dict.fromkeys(str(s) for s in source_ids))
    notes = list(dict.fromkeys(str(n) for n in note_ids))
    result = RetrievalResult(mode="hybrid")
    if not question.strip() or not (sources or notes or extra_rankings):
        result.steps = [RetrievalStep(kind="scope", detail="nothing to search")]
        result.low_relevance = True
        return result
    steps.append(
        RetrievalStep(
            kind="scope", detail=f"{len(sources)} sources, {len(notes)} notes"
        )
    )

    embedding = await _embed_question(question)
    vector_rows: List[Dict[str, Any]] = []
    if embedding is not None:
        try:
            vector_rows = await _vector_candidates(
                embedding, sources, notes, CANDIDATES_PER_RANKER
            )
        except Exception as e:
            logger.warning(f"Chat retrieval: vector search failed ({e})")
        steps.append(
            RetrievalStep(kind="vector", detail=f"{len(vector_rows)} candidates")
        )
    else:
        steps.append(RetrievalStep(kind="vector", detail="skipped: no embedding model"))
    text_rows, query_count = await _text_candidates(
        question, sources, notes, CANDIDATES_PER_RANKER
    )
    steps.append(
        RetrievalStep(
            kind="text",
            detail=f"{len(text_rows)} candidates from {query_count} queries",
        )
    )

    rows: Dict[str, Dict[str, Any]] = {}
    for row in [*vector_rows, *text_rows]:
        key = str(row["id"])
        merged = rows.setdefault(key, dict(row))
        for field in ("similarity", "text_score"):
            if row.get(field) is not None:
                merged[field] = row[field]
    if embedding is not None:
        missing = [k for k, r in rows.items() if r.get("similarity") is None]
        try:
            for key, value in (await _similarities(embedding, missing)).items():
                if key in rows and value is not None:
                    rows[key]["similarity"] = value
        except Exception as e:
            logger.debug(f"Chat retrieval: similarity backfill failed ({e})")

    titles = await _titles(
        [str(r["source"]) for r in rows.values() if not r.get("note")],
        [k for k, r in rows.items() if r.get("note")],
    )
    passages: Dict[str, Dict[str, Any]] = {}
    for key, row in rows.items():
        passage = _passage(row, titles)
        passage["vector_score"] = row.get("similarity")
        passage["text_score"] = row.get("text_score")
        passages[key] = passage

    rankings: List[List[str]] = [
        [str(r["id"]) for r in vector_rows],
        [str(r["id"]) for r in text_rows],
    ]
    by_chunk = {
        (p["ref_id"], p["chunk_order"]): key
        for key, p in passages.items()
        if p["chunk_order"] is not None
    }
    for extra in extra_rankings or []:
        ranking: List[str] = []
        for item in extra:
            ref_id = str(item.get("ref_id") or "")
            if not ref_id:
                continue
            # A graph passage of a chunk the other rankers found is the same
            # passage: fuse on the chunk.
            key = by_chunk.get((ref_id, item.get("chunk_order"))) or (
                f"{ref_id}#{item.get('chunk_order')}"
            )
            if key not in passages:
                passages[key] = blank_passage(
                    **{**item, "origin": extra_label, "score": 0.0}
                )
                passages[key]["content"] = str(item.get("content") or "")[
                    :PASSAGE_CHARS
                ]
            ranking.append(key)
        rankings.append(ranking)
        steps.append(RetrievalStep(kind=extra_label, detail=f"{len(ranking)} passages"))

    fused = rrf_fuse([r for r in rankings if r])
    steps.append(RetrievalStep(kind="fusion", detail=f"{len(fused)} passages fused"))
    ordered = []
    for key, fused_score in fused:
        passage = passages[key]
        passage["fused_score"] = round(fused_score, 6)
        ordered.append(passage)

    reranked = False
    if rerank_mode != "off" and ordered:
        head = ordered[:RERANK_CANDIDATES]
        try:
            from open_notebook.chat.rerank import rerank

            scores = await rerank(
                question, [p["content"] for p in head], mode=rerank_mode
            )
        except Exception as e:
            logger.warning(f"Chat retrieval: rerank failed ({e})")
            scores = None
        if scores is not None:
            reranked = True
            for passage, score in zip(head, scores):
                passage["rerank_score"] = round(float(score), 4)
            head.sort(key=lambda p: -(p["rerank_score"] or 0.0))
            ordered = head + ordered[RERANK_CANDIDATES:]
            steps.append(
                RetrievalStep(kind="rerank", detail=f"{len(head)} passages rescored")
            )
        else:
            steps.append(RetrievalStep(kind="rerank", detail="no reranker available"))

    absolute = embedding is not None or reranked
    best_text = max((p["text_score"] or 0.0 for p in ordered), default=0.0) or 1.0
    for passage in ordered:
        if reranked and passage["rerank_score"] is not None:
            score = passage["rerank_score"]
        elif passage["vector_score"] is not None:
            score = float(passage["vector_score"])
        elif absolute:
            # Found by full text or the graph only, with no embedding to judge.
            score = 0.0 if passage["text_score"] is None else 0.25
        else:
            score = (passage["text_score"] or 0.0) / best_text
        passage["score"] = round(max(0.0, min(1.0, score)), 4)

    if absolute and min_score > 0:
        kept = [p for p in ordered if p["score"] >= min_score]
        steps.append(
            RetrievalStep(
                kind="threshold",
                detail=f"{len(ordered) - len(kept)} below {min_score:.2f} dropped",
            )
        )
        ordered = kept
    chosen = ordered[:top_k]
    await _offsets(chosen)
    await _timestamps(chosen)
    steps.append(RetrievalStep(kind="select", detail=f"{len(chosen)} passages kept"))

    best = max((p["score"] for p in chosen), default=0.0)
    result.passages = chosen
    result.steps = steps
    result.absolute_scores = absolute
    result.low_relevance = not chosen or (absolute and best < LOW_RELEVANCE_SCORE)
    return result


def passages_to_context(passages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The chat context for retrieved passages, in Library Chat's shape:
    sources with `excerpts`, notes with `content`."""
    sources: Dict[str, Dict[str, Any]] = {}
    notes: Dict[str, Dict[str, Any]] = {}
    for passage in passages:
        ref_id = passage["ref_id"]
        if ref_id.startswith("note:"):
            notes.setdefault(
                ref_id,
                {
                    "id": ref_id,
                    "title": passage["title"],
                    "content": passage["content"],
                },
            )
        elif ref_id.startswith("source:"):
            entry = sources.setdefault(
                ref_id, {"id": ref_id, "title": passage["title"], "excerpts": []}
            )
            entry["excerpts"].append(passage["content"])
    return {"sources": list(sources.values()), "notes": list(notes.values())}


def context_item_ids(context: Optional[Dict[str, Any]]) -> Tuple[List[str], List[str]]:
    """Source and note ids present in a built notebook context."""
    context = context or {}
    sources = [
        str(s.get("id"))
        for s in context.get("sources") or []
        if isinstance(s, dict) and str(s.get("id") or "").startswith("source:")
    ]
    notes = [
        str(n.get("id"))
        for n in context.get("notes") or []
        if isinstance(n, dict) and str(n.get("id") or "").startswith("note:")
    ]
    return sources, notes


async def gather_safely(*aws: Any) -> List[Any]:
    """Await several coroutines; failures come back as None."""
    results = await asyncio.gather(*aws, return_exceptions=True)
    return [None if isinstance(r, BaseException) else r for r in results]
