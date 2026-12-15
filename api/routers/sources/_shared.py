"""Helpers shared by the sources endpoints: error capping and the response
builder."""

from typing import Any, Dict, Optional, Tuple

from api.models import AssetModel, SourceResponse
from api.permissions import Principal, accessible_notebook_ids, caller
from open_notebook.database.repository import ensure_record_id
from open_notebook.domain.notebook import Source


async def readable_items_clause(
    principal: Principal, edge: str = "reference", field: str = "id"
) -> Tuple[str, Dict[str, Any]]:
    """
    A WHERE condition limiting sources (``edge="reference"``) or notes
    (``edge="artifact"``) to those the caller can read: in a notebook they can
    read, or their own (not for an access key limited to some notebooks).
    Empty for a caller who reads everything (ADR-029).
    """
    principal = caller(principal)
    allowed = await accessible_notebook_ids(principal)
    if allowed is None:
        return "", {}
    params: Dict[str, Any] = {
        "readable_notebooks": [ensure_record_id(n) for n in sorted(allowed)]
    }
    clause = (
        f"{field} IN (SELECT VALUE in FROM {edge} WHERE out IN $readable_notebooks)"
    )
    if principal.user_id and principal.notebook_ids is None:
        clause = f"({clause} OR owner = $readable_owner)"
        params["readable_owner"] = ensure_record_id(principal.user_id)
    return clause, params


async def readable_sources_clause(principal: Principal) -> Tuple[str, Dict[str, Any]]:
    return await readable_items_clause(principal, "reference")


def _truncate_error(msg: Optional[str], limit: int = 200) -> Optional[str]:
    """Cap error text surfaced to clients.

    Command/processing failures can carry arbitrary internal exception text;
    return at most ``limit`` characters so a raw traceback message can't leak
    to the API response. ``None`` passes through unchanged.
    """
    if not msg:
        return msg
    return msg if len(msg) <= limit else msg[:limit] + "…"


def _with_truncated_error(
    processing_info: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Cap the failure reason in a source's processing info before returning it."""
    if processing_info and processing_info.get("error"):
        return {**processing_info, "error": _truncate_error(processing_info["error"])}
    return processing_info


def _source_to_response(
    source: Source, embedded_chunks: int = 0, **extras: Any
) -> SourceResponse:
    """Build a SourceResponse from a Source, deriving the shared fields.

    Endpoint-specific fields (command_id, status, processing_info, notebooks,
    file_available, ...) are passed as keyword arguments and override the
    derived values.
    """
    fields: dict[str, Any] = {
        "id": source.id or "",
        "title": source.title,
        "topics": source.topics or [],
        "asset": AssetModel(
            file_path=source.asset.file_path,
            url=source.asset.url,
        )
        if source.asset
        else None,
        "full_text": source.full_text,
        "embedded": embedded_chunks > 0,
        "embedded_chunks": embedded_chunks,
        "created": str(source.created),
        "updated": str(source.updated),
    }
    fields.update(extras)
    return SourceResponse(**fields)
