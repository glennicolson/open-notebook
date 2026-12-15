"""Duplicate detection for the add-source flow (#257)."""

import os
from typing import Any, List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger

from api.credentials_service import validate_url
from api.models import (
    DuplicateCheckRequest,
    DuplicateCheckResponse,
    DuplicateSourceInfo,
)
from api.permissions import Principal, get_principal
from open_notebook.database.repository import repo_query
from open_notebook.exceptions import InvalidInputError
from open_notebook.utils.source_dedup import (
    content_hash,
    normalize_filename,
    normalize_source_url,
)

router = APIRouter()


def _row_to_duplicate_info(row: dict, match_reason: str) -> DuplicateSourceInfo:
    asset = row.get("asset") or {}
    filename = None
    if asset.get("file_path"):
        filename = os.path.basename(str(asset.get("file_path")))
    full_text = row.get("full_text") or ""
    return DuplicateSourceInfo(
        id=str(row.get("id")),
        title=row.get("title"),
        filename=filename,
        url=asset.get("url"),
        created=str(row.get("created")) if row.get("created") else None,
        updated=str(row.get("updated")) if row.get("updated") else None,
        excerpt=full_text[:200] if full_text else None,
        match_reason=match_reason,
    )


async def find_duplicate_sources(
    source_type: Optional[str] = None,
    url: Optional[str] = None,
    title: Optional[str] = None,
    content: Optional[str] = None,
    filename: Optional[str] = None,
    principal: Optional[Principal] = None,
) -> List[DuplicateSourceInfo]:
    """Find existing sources matching the candidate (#257).

    Filters rows by candidate keys (URL host, stored full text, title,
    uploaded file) instead of scanning the whole table, then compares
    normalized values in Python. Priority order: normalized URL for links,
    exact content hash for text sources, normalized filename/title as a weak
    fallback. Returns [] (never raises) so a duplicate lookup can never block
    source creation.
    """
    norm_url = normalize_source_url(url) if url else None
    wanted_hash = content_hash(content)
    norm_title = normalize_filename(title)
    norm_filename = normalize_filename(filename)
    weak = norm_filename or (norm_title if source_type != "link" else None)

    try:
        host = urlparse(norm_url).hostname if norm_url else None
    except ValueError:
        host = None
    clauses: List[str] = []
    params: dict[str, Any] = {}
    if host:
        clauses.append(
            "(asset.url != NONE AND "
            "string::contains(string::lowercase(asset.url), $host))"
        )
        params["host"] = host
    if wanted_hash:
        # Bounded prefilter: stored full_text is un-normalized and the hash
        # ignores whitespace, so the bounds are proportional (half to double)
        # rather than a fixed margin, and the exact hash compare decides. The
        # DB still skips wildly mismatched rows before any copying+hashing.
        raw_len = len(content or "")
        clauses.append(
            "(full_text != NONE AND string::len(full_text) >= $min_len "
            "AND string::len(full_text) <= $max_len)"
        )
        params["min_len"] = raw_len // 2
        params["max_len"] = raw_len * 2 + 512
    if weak:
        clauses.append(
            "((title != NONE AND string::lowercase(string::trim(title)) = $weak_title) "
            "OR (asset.file_path != NONE AND "
            "string::contains(string::lowercase(asset.file_path), $weak_file)))"
        )
        params["weak_title"] = weak
        params["weak_file"] = weak.rsplit(".", 1)[0] if "." in weak else weak
    if not clauses:
        return []
    where = " OR ".join(clauses)
    if principal is not None:
        # Only sources the caller can read (ADR-029): a probe must not say
        # what is in someone else's notebooks.
        from api.routers.sources._shared import readable_sources_clause

        readable, readable_params = await readable_sources_clause(principal)
        if readable:
            where = f"({where}) AND {readable}"
            params.update(readable_params)
    # Select full_text only for rows that can content-match; filename/URL-only
    # candidates skip the heavy column in the query and get excerpt=NONE.
    want_text = bool(wanted_hash)
    try:
        rows = await repo_query(
            "SELECT id, title, asset, created, updated"
            + (", full_text" if want_text else "")
            + " FROM source WHERE "
            + where,
            params,
        )
    except Exception as e:  # pragma: no cover - defensive
        logger.warning(f"Duplicate lookup skipped (query failed): {e}")
        return []
    duplicates: List[DuplicateSourceInfo] = []
    for row in rows:
        asset = row.get("asset") or {}
        if norm_url and asset.get("url"):
            try:
                if normalize_source_url(str(asset["url"])) == norm_url:
                    duplicates.append(_row_to_duplicate_info(row, "url"))
                    continue
            except ValueError:
                pass
        if wanted_hash and row.get("full_text"):
            if content_hash(str(row["full_text"])) == wanted_hash:
                duplicates.append(_row_to_duplicate_info(row, "content"))
                continue
        candidates = [normalize_filename(row.get("title"))]
        if asset.get("file_path"):
            candidates.append(
                normalize_filename(os.path.basename(str(asset["file_path"])))
            )
        if weak and weak in candidates:
            duplicates.append(_row_to_duplicate_info(row, "filename"))
    return duplicates


@router.post("/sources/check-duplicates", response_model=DuplicateCheckResponse)
async def check_duplicates(
    payload: DuplicateCheckRequest, principal: Principal = Depends(get_principal)
):
    """Pre-creation duplicate probe for the add-source flow (#257).

    Returns matching sources with a summary (title, filename, dates, excerpt)
    so the client can warn and offer Cancel vs Proceed-anyway. Never blocks:
    returns an empty list when nothing matches or the lookup fails.
    """
    if payload.type == "link" and not payload.url:
        raise InvalidInputError("URL is required for link type")
    if payload.url:
        # Same SSRF guard as source creation: never normalize or echo a URL
        # that points at internal/metadata addresses.
        try:
            await validate_url(payload.url, "source")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    duplicates = await find_duplicate_sources(
        source_type=payload.type,
        url=payload.url,
        title=payload.title,
        content=payload.content,
        filename=payload.filename,
        principal=principal,
    )
    return DuplicateCheckResponse(duplicates=duplicates)
