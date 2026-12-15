"""Keep the newest Studio output versions, drop the rest (ADR-034).

Every completed generation, revision and restore adds a version, so an output
revised many times would grow without end. After each new version only the
newest ``OPEN_NOTEBOOK_ARTIFACT_VERSIONS_KEEP`` (default 50, 1-1000) are kept.
A dropped version's file folder (``data/artifacts/<key>/v<N>/``) is deleted
unless a kept version still points into it: a restore shares the files of the
version it restored instead of copying them.
"""

import os
import shutil
from typing import Any, Dict, List, Set

from loguru import logger

from open_notebook.artifacts.files import artifact_key, artifacts_root
from open_notebook.database.repository import ensure_record_id, repo_query

KEEP_ENV = "OPEN_NOTEBOOK_ARTIFACT_VERSIONS_KEEP"
DEFAULT_KEEP = 50
MIN_KEEP, MAX_KEEP = 1, 1000


def versions_to_keep() -> int:
    raw = (os.environ.get(KEEP_ENV) or "").strip()
    if not raw:
        return DEFAULT_KEEP
    try:
        value = int(raw)
    except ValueError:
        logger.warning(
            f"{KEEP_ENV}={raw!r} is not a whole number; using {DEFAULT_KEEP}"
        )
        return DEFAULT_KEEP
    clamped = min(max(value, MIN_KEEP), MAX_KEEP)
    if clamped != value:
        logger.warning(f"{KEEP_ENV}={raw!r} is out of range; using {clamped}")
    return clamped


def _folders(files: List[Dict[str, Any]]) -> Set[str]:
    """The ``<key>/v<N>`` folders that a version's file records point into."""
    folders: Set[str] = set()
    for record in files or []:
        parts = str(record.get("path") or "").split("/")
        if len(parts) >= 3:
            folders.add("/".join(parts[:2]))
    return folders


async def prune_artifact_versions(artifact_id: str, keep: int | None = None) -> int:
    """Delete all but the newest ``keep`` versions. Returns how many went."""
    keep = keep or versions_to_keep()
    rows = await repo_query(
        "SELECT number, files FROM artifact_version WHERE artifact = $artifact "
        "ORDER BY number DESC",
        {"artifact": ensure_record_id(artifact_id)},
    )
    if len(rows) <= keep:
        return 0
    kept, dropped = rows[:keep], rows[keep:]
    oldest_kept = int(kept[-1]["number"])
    await repo_query(
        "DELETE artifact_version WHERE artifact = $artifact AND number < $number",
        {"artifact": ensure_record_id(artifact_id), "number": oldest_kept},
    )
    in_use: Set[str] = set()
    for row in kept:
        in_use |= _folders(row.get("files") or [])
    root = artifacts_root()
    key = artifact_key(artifact_id)
    for row in dropped:
        folder_name = f"{key}/v{int(row['number'])}"
        if folder_name in in_use:
            continue
        folder = root / key / f"v{int(row['number'])}"
        if folder.is_dir() and folder.resolve().is_relative_to(root):
            shutil.rmtree(folder, ignore_errors=True)
    return len(dropped)
