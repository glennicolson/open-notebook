"""Re-sync of changed sources (ADR-035).

A source that came from somewhere that can change (a web page, a feed item,
a watched folder, Zotero, a connector, a crawl) can be checked again. The
check is as cheap as the origin allows: a conditional GET with the stored
ETag / Last-Modified for links, the file's hash for folders, the item version
for Zotero and connectors. Only when something changed is the content
extracted again; when the new text differs from the stored one (by SHA-256),
the source is updated **in place**: same id, same notebooks, same notes, new
text and embeddings. Insights are kept.

Each change is recorded in ``source_change`` with the character ranges of the
old text that changed. Citation verifications whose passages
(``source:x#start-end``) fall in those ranges get them listed in
``stale_passages``, so the chat can show them as possibly stale.

The per-notebook policy (off / daily / weekly) is a ``resync`` schedule that
runs ``resync_notebook``; "Check for updates" on a source runs
``resync_source``.
"""

import asyncio
import difflib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import httpx
from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    OpenNotebookError,
)
from open_notebook.extraction.transcripts import clean_transcript_segments
from open_notebook.scheduler import store as schedule_store
from open_notebook.utils.content_hash import content_hash
from open_notebook.utils.safe_http import safe_get
from open_notebook.utils.url_validation import validate_public_url

RESYNC_POLICIES = ("off", "daily", "weekly")
RESYNCABLE_KINDS = ("url", "feed", "folder", "zotero", "connector", "crawl")
MAX_SOURCES_PER_RUN = 300
# Daily and weekly checks run at night, in UTC.
_POLICY_SPECS: Dict[str, Dict[str, Any]] = {
    "daily": {"kind": "daily", "time": "03:30"},
    "weekly": {"kind": "weekly", "weekday": 6, "time": "03:30"},
}
_PASSAGE_RE = re.compile(r"(source:[A-Za-z0-9_]+)#(\d+)-(\d+)")

# (content_state) -> extracted text. The default runs the source graph's
# extraction step without saving anything.
Extractor = Callable[[Dict[str, Any]], Awaitable[Tuple[str, Dict[str, Any]]]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def default_extract(content_state: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    from open_notebook.graphs.source import content_process

    result = await content_process(
        {"content_state": content_state, "source_id": ""}  # type: ignore[typeddict-item]
    )
    extraction = result["extraction"]
    return extraction.content, dict(extraction.metadata or {})


def origin_of(source: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The source's origin, with a plain asset URL counting as kind "url"."""
    origin = source.get("origin")
    if isinstance(origin, dict) and origin.get("kind") in RESYNCABLE_KINDS:
        return origin
    url = ((source.get("asset") or {}) or {}).get("url")
    if url:
        return {"kind": "url", "url": url}
    return None


def changed_ranges(old: str, new: str) -> List[List[int]]:
    """Character ranges of ``old`` that differ in ``new`` (line granularity).

    A pure insertion is reported as an empty range at its position.
    """
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)
    offsets = [0]
    for line in old_lines:
        offsets.append(offsets[-1] + len(line))
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    ranges: List[List[int]] = []
    for tag, i1, i2, _, _ in matcher.get_opcodes():
        if tag == "equal":
            continue
        ranges.append([offsets[i1], offsets[i2]])
    return ranges


def _overlaps(start: int, end: int, ranges: List[List[int]]) -> bool:
    for r_start, r_end in ranges:
        if r_start == r_end:
            if start <= r_start <= end:
                return True
        elif start < r_end and r_start < end:
            return True
    return False


async def mark_stale_citations(source_id: str, ranges: List[List[int]]) -> int:
    """Flag verified citations that point into changed text. Returns count."""
    if not ranges:
        return 0
    rows = await repo_query(
        "SELECT id, result, stale_passages FROM citation_verification "
        "WHERE string::contains(<string> result, $needle)",
        {"needle": f"{source_id}#"},
    )
    flagged = 0
    for row in rows or []:
        dumped = json.dumps(row.get("result"), default=str)
        stale = set(row.get("stale_passages") or [])
        found = set()
        for match in _PASSAGE_RE.finditer(dumped):
            if match.group(1) != source_id:
                continue
            start, end = int(match.group(2)), int(match.group(3))
            if _overlaps(start, end, ranges):
                found.add(match.group(0))
        if found - stale:
            await repo_query(
                "UPDATE $id SET stale_passages = $stale, stale_at = $now",
                {
                    "id": ensure_record_id(str(row["id"])),
                    "stale": sorted(stale | found),
                    "now": _now(),
                },
            )
            flagged += len(found - stale)
    return flagged


async def _load_source(source_id: str) -> Dict[str, Any]:
    if not str(source_id).startswith("source:"):
        raise NotFoundError("Source not found")
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(source_id)})
    if not rows:
        raise NotFoundError("Source not found")
    return rows[0]


async def _record_check(
    source_id: str, status: str, fields: Optional[Dict[str, Any]] = None
) -> None:
    values: Dict[str, Any] = {"last_checked_at": _now(), "check_status": status}
    values.update(fields or {})
    await repo_query(
        "UPDATE $id MERGE $values",
        {"id": ensure_record_id(source_id), "values": values},
    )


async def apply_new_text(
    source_id: str,
    new_text: str,
    *,
    metadata: Optional[Dict[str, Any]] = None,
    remote: Optional[Dict[str, Any]] = None,
    embed: bool = True,
) -> bool:
    """Replace a source's text in place if it changed. Returns True if it did."""
    source = await _load_source(source_id)
    old_text = str(source.get("full_text") or "")
    new_hash = content_hash(new_text)
    old_hash = source.get("content_hash") or content_hash(old_text)
    if not new_text.strip():
        raise InvalidInputError("The updated content is empty; the source was kept")
    if new_hash == old_hash:
        await _record_check(
            source_id, "unchanged", {**(remote or {}), "content_hash": new_hash}
        )
        return False

    ranges = changed_ranges(old_text, new_text)
    values: Dict[str, Any] = {
        **(remote or {}),
        "full_text": new_text,
        "content_hash": new_hash,
        "content_changed_at": _now(),
        "last_checked_at": _now(),
        "check_status": "updated",
    }
    segments = clean_transcript_segments(
        (metadata or {}).get("transcript_segments")
    )
    if segments:
        values["transcript_segments"] = segments
    await repo_query(
        "UPDATE $id MERGE $values",
        {"id": ensure_record_id(source_id), "values": values},
    )
    await repo_query(
        "CREATE source_change SET source = $source, old_hash = $old, new_hash = $new, "
        "changed_ranges = $ranges, old_length = $old_length, new_length = $new_length",
        {
            "source": ensure_record_id(source_id),
            "old": old_hash,
            "new": new_hash,
            "ranges": ranges[:500],
            "old_length": len(old_text),
            "new_length": len(new_text),
        },
    )
    try:
        flagged = await mark_stale_citations(source_id, ranges)
        if flagged:
            logger.info(f"Source {source_id}: {flagged} cited passage(s) may be stale")
    except Exception as e:  # best effort: the text update already happened
        logger.warning(f"Could not flag stale citations of {source_id}: {e}")

    if embed:
        embedded = await repo_query(
            "SELECT count() AS n FROM source_embedding WHERE source = $id GROUP ALL",
            {"id": ensure_record_id(source_id)},
        )
        if embedded and int(embedded[0].get("n") or 0) > 0:
            from open_notebook.domain.notebook import Source

            refreshed = await Source.get(source_id)
            await refreshed.vectorize()
    return True


# --- checks per origin ---------------------------------------------------------


async def _check_url(
    source: Dict[str, Any],
    origin: Dict[str, Any],
    extract: Extractor,
    client: Optional[httpx.AsyncClient],
) -> Dict[str, Any]:
    url = str(origin.get("url") or (source.get("asset") or {}).get("url") or "")
    if not url:
        return {"status": "not_supported"}
    public_only = bool(origin.get("public_only"))

    async def public_hop(hop: str) -> None:
        await validate_public_url(hop)

    headers: Dict[str, str] = {}
    if source.get("remote_etag"):
        headers["If-None-Match"] = str(source["remote_etag"])
    if source.get("remote_last_modified"):
        headers["If-Modified-Since"] = str(source["remote_last_modified"])
    response = await safe_get(
        url,
        "Source re-sync",
        client=client,
        headers=headers,
        max_bytes=50 * 1024 * 1024,
        hop_check=public_hop if public_only else None,
    )
    remote = {
        "remote_etag": response.headers.get("etag") or source.get("remote_etag"),
        "remote_last_modified": response.headers.get("last-modified")
        or source.get("remote_last_modified"),
    }
    if response.status_code == 304:
        await _record_check(str(source["id"]), "unchanged", remote)
        return {"status": "unchanged"}
    remote["remote_hash"] = content_hash(response.content)
    if source.get("remote_hash") and remote["remote_hash"] == source["remote_hash"]:
        await _record_check(str(source["id"]), "unchanged", remote)
        return {"status": "unchanged"}
    content_type = response.headers.get("content-type", "").lower()
    if origin.get("crawled") and "html" in content_type:
        # A crawled page: read it the way the crawl did.
        from open_notebook.crawler import html_to_page

        title, markdown, _, _ = html_to_page(response.text, url)
        text = f"# {title}\n\nSource: {url}\n\n{markdown}"
        metadata: Dict[str, Any] = {}
    else:
        content_state: Dict[str, Any] = {"url": url}
        if public_only:
            content_state["public_only"] = True
        text, metadata = await extract(content_state)
    changed = await apply_new_text(
        str(source["id"]), text, metadata=metadata, remote=remote
    )
    return {"status": "updated" if changed else "unchanged"}


async def _watcher(origin: Dict[str, Any]) -> Dict[str, Any]:
    from open_notebook.watchers.service import get_watcher

    return await get_watcher(str(origin.get("watcher") or ""))


async def _check_folder(
    source: Dict[str, Any], origin: Dict[str, Any], extract: Extractor
) -> Dict[str, Any]:
    from open_notebook.watchers.folder import copy_into_uploads, resolve_watch_folder

    watcher = await _watcher(origin)
    root = resolve_watch_folder(str((watcher.get("config") or {}).get("path") or ""))
    relative = str(origin.get("external_id") or "")
    path = Path(os.path.realpath(root / relative))
    if not path.is_relative_to(root) or not path.is_file():
        await _record_check(str(source["id"]), "missing")
        return {"status": "missing"}
    data = await asyncio.to_thread(path.read_bytes)
    remote_hash = content_hash(data)
    if source.get("remote_hash") == remote_hash:
        await _record_check(str(source["id"]), "unchanged")
        return {"status": "unchanged"}
    copy = await asyncio.to_thread(copy_into_uploads, str(path), root)
    text, metadata = await extract({"file_path": copy, "delete_source": True})
    changed = await apply_new_text(
        str(source["id"]), text, metadata=metadata, remote={"remote_hash": remote_hash}
    )
    return {"status": "updated" if changed else "unchanged"}


async def _check_zotero(
    source: Dict[str, Any],
    origin: Dict[str, Any],
    extract: Extractor,
    client: Optional[httpx.AsyncClient],
) -> Dict[str, Any]:
    from open_notebook.utils.encryption import decrypt_value
    from open_notebook.watchers import zotero

    watcher = await _watcher(origin)
    config = zotero.validate_zotero_config(watcher.get("config") or {})
    api_key = decrypt_value(watcher["secret"]) if watcher.get("secret") else ""
    key = str(origin.get("external_id") or "")
    if not zotero._KEY_RE.match(key):
        return {"status": "not_supported"}
    base = zotero._library_url(config)
    headers = zotero._headers(api_key)
    response = await safe_get(
        f"{base}/items/{key}",
        zotero.PURPOSE,
        client=client,
        headers=headers,
        params={"format": "json"},
        allow_statuses=(404,),
    )
    if response.status_code == 404:
        await _record_check(str(source["id"]), "missing")
        return {"status": "missing"}
    record = response.json()
    version = str(record.get("version") or "")
    if version and version == source.get("remote_version"):
        await _record_check(str(source["id"]), "unchanged")
        return {"status": "unchanged"}
    file_path = await zotero._make_fetcher(base, headers, record, client)()
    if file_path:
        content_state: Dict[str, Any] = {"file_path": file_path, "delete_source": True}
    else:
        url = zotero._item_url(record.get("data") or {})
        if not url:
            await _record_check(
                str(source["id"]), "unchanged", {"remote_version": version}
            )
            return {"status": "unchanged"}
        await validate_public_url(url)
        content_state = {"url": url, "public_only": True}
    text, metadata = await extract(content_state)
    changed = await apply_new_text(
        str(source["id"]), text, metadata=metadata, remote={"remote_version": version}
    )
    return {"status": "updated" if changed else "unchanged"}


async def _check_crawl(
    source: Dict[str, Any],
    origin: Dict[str, Any],
    client: Optional[httpx.AsyncClient],
) -> Dict[str, Any]:
    from open_notebook.crawler import CrawlOptions, combine_pages, crawl_site

    options = CrawlOptions(**(origin.get("options") or {}))
    result = await crawl_site(options, client=client)
    if not result.pages:
        await _record_check(str(source["id"]), "error")
        return {"status": "error", "message": "No page could be read"}
    text = combine_pages(result, options.start_url)
    changed = await apply_new_text(str(source["id"]), text)
    return {"status": "updated" if changed else "unchanged"}


async def _check_connector(
    source: Dict[str, Any],
    origin: Dict[str, Any],
    extract: Extractor,
    client: Optional[httpx.AsyncClient],
) -> Dict[str, Any]:
    from open_notebook.connectors import service as connectors

    return await connectors.refresh_source(
        source, origin, extract=extract, client=client
    )


async def check_source(
    source_id: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    extract: Extractor = default_extract,
) -> Dict[str, Any]:
    """Check one source for changes. Never raises for a fetch failure: the
    outcome is stored on the source (``check_status``) and returned."""
    source = await _load_source(source_id)
    origin = origin_of(source)
    if origin is None:
        return {"status": "not_supported"}
    kind = origin["kind"]
    try:
        if kind in ("url", "feed"):
            result = await _check_url(source, origin, extract, client)
        elif kind == "folder":
            result = await _check_folder(source, origin, extract)
        elif kind == "zotero":
            result = await _check_zotero(source, origin, extract, client)
        elif kind == "crawl":
            result = await _check_crawl(source, origin, client)
        elif kind == "connector":
            result = await _check_connector(source, origin, extract, client)
        else:  # pragma: no cover - filtered by origin_of
            result = {"status": "not_supported"}
    except NotFoundError as e:
        # The feed or connector it came from was deleted.
        await _record_check(source_id, "orphaned")
        return {"status": "orphaned", "message": str(e)}
    except (OpenNotebookError, ValueError) as e:
        logger.warning(f"Re-sync of {source_id} failed: {e}")
        await _record_check(source_id, "error")
        return {"status": "error", "message": str(e)[:300]}
    return result


async def resync_notebook(
    notebook_id: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    extract: Extractor = default_extract,
) -> Dict[str, int]:
    """Check every source of a notebook that has a remote origin."""
    rows = await repo_query(
        "SELECT id, origin, asset, last_checked_at FROM source WHERE id IN "
        "(SELECT VALUE in FROM reference WHERE out = $notebook) "
        "ORDER BY last_checked_at ASC LIMIT $limit",
        {"notebook": ensure_record_id(notebook_id), "limit": MAX_SOURCES_PER_RUN},
    )
    counts = {"checked": 0, "updated": 0, "errors": 0}
    for row in rows or []:
        if origin_of(row) is None:
            continue
        result = await check_source(str(row["id"]), client=client, extract=extract)
        counts["checked"] += 1
        if result["status"] == "updated":
            counts["updated"] += 1
        elif result["status"] == "error":
            counts["errors"] += 1
    return counts


# --- per-notebook policy -----------------------------------------------------


async def get_policy(notebook_id: str) -> Dict[str, Any]:
    rows = await repo_query(
        "SELECT resync_policy FROM $id", {"id": ensure_record_id(notebook_id)}
    )
    if not rows:
        raise NotFoundError("Notebook not found")
    policy = rows[0].get("resync_policy") or "off"
    schedule = await schedule_store.get_schedule_for(notebook_id)
    return {
        "policy": policy,
        "next_run_at": (schedule or {}).get("next_run_at") if policy != "off" else None,
        "last_run_at": (schedule or {}).get("last_run_at"),
    }


async def set_policy(notebook_id: str, policy: str) -> Dict[str, Any]:
    if policy not in RESYNC_POLICIES:
        raise InvalidInputError("The policy must be off, daily or weekly")
    rows = await repo_query(
        "UPDATE $id SET resync_policy = $policy RETURN AFTER",
        {"id": ensure_record_id(notebook_id), "policy": policy},
    )
    if not rows:
        raise NotFoundError("Notebook not found")
    if policy == "off":
        await schedule_store.delete_schedule_for(notebook_id)
    else:
        await schedule_store.upsert_schedule(
            "resync", notebook_id, _POLICY_SPECS[policy]
        )
    return await get_policy(notebook_id)


async def list_changes(source_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    return await repo_query(
        "SELECT * FROM source_change WHERE source = $source ORDER BY created DESC "
        "LIMIT $limit",
        {"source": ensure_record_id(source_id), "limit": limit},
    )
