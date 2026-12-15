"""Search source chunks of some types only: tables, figures, text (ADR-036)."""

from typing import Any, Dict, List, Optional, Sequence

from loguru import logger

from open_notebook.access import restrict_scope
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.notebook import _scope_record_ids
from open_notebook.exceptions import DatabaseOperationError, InvalidInputError
from open_notebook.utils.structured_chunks import CHUNK_TYPES


def normalize_chunk_types(chunk_types: Optional[Sequence[str]]) -> List[str]:
    wanted = [str(kind).strip().lower() for kind in chunk_types or []]
    unknown = [kind for kind in wanted if kind not in CHUNK_TYPES]
    if unknown:
        raise InvalidInputError(
            f"Unknown chunk type(s): {', '.join(unknown)}. "
            f"Use {', '.join(CHUNK_TYPES)}."
        )
    return sorted(set(wanted)) or list(CHUNK_TYPES)


async def chunk_vector_search(
    keyword: str,
    results: int,
    chunk_types: Sequence[str],
    minimum_score: float = 0.2,
    notebook_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    if not keyword:
        raise InvalidInputError("Search keyword cannot be empty")
    types = normalize_chunk_types(chunk_types)
    allowed = await restrict_scope(notebook_ids)
    if allowed is None:
        return []
    notebook_ids = allowed or notebook_ids
    try:
        from open_notebook.observability.context import usage_scope
        from open_notebook.utils.embedding import generate_embedding

        with usage_scope(feature="search"):
            embed = await generate_embedding(keyword)
        rows = await repo_query(
            "SELECT * FROM fn::chunk_search($embed, $results, $types, "
            "$minimum_score, $notebook_ids)",
            {
                "embed": embed,
                "results": results,
                "types": types,
                "minimum_score": minimum_score,
                "notebook_ids": _scope_record_ids(notebook_ids),
            },
        )
    except Exception as e:
        logger.error(f"Chunk search failed: {e}")
        raise DatabaseOperationError(e)
    return sorted(
        rows or [],
        key=lambda row: (-float(row.get("similarity") or 0.0), str(row.get("id"))),
    )


async def chunk_text_search(
    keyword: str,
    results: int,
    chunk_types: Sequence[str],
    notebook_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    if not keyword:
        raise InvalidInputError("Search keyword cannot be empty")
    types = normalize_chunk_types(chunk_types)
    allowed = await restrict_scope(notebook_ids)
    if allowed is None:
        return []
    scope = _scope_record_ids(allowed)
    try:
        sources = None
        if scope:
            sources = await repo_query(
                "SELECT VALUE in FROM reference WHERE out IN $notebook_ids",
                {"notebook_ids": scope},
            )
            if not sources:
                return []
        rows = await repo_query(
            "SELECT id, source.id AS parent_id, source.title AS title, "
            "search::highlight('`', '`', 1) AS content, "
            "(chunk_type OR 'text') AS chunk_type, search::score(1) AS relevance "
            "FROM source_embedding WHERE content @1@ $query "
            "AND ((chunk_type != NONE AND $types CONTAINS chunk_type) OR "
            "(chunk_type = NONE AND $types CONTAINS 'text')) "
            "AND ($sources = NONE OR source IN $sources) "
            "ORDER BY relevance DESC LIMIT $results",
            {
                "query": keyword,
                "types": types,
                "results": results,
                "sources": [ensure_record_id(str(s)) for s in sources]
                if sources is not None
                else None,
            },
        )
    except Exception as e:
        logger.error(f"Chunk text search failed: {e}")
        raise DatabaseOperationError(e)
    return rows or []
