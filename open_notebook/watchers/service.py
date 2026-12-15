"""Watcher records and the run that turns new items into sources."""

from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

import httpx
from loguru import logger

from open_notebook.access import acting_user_id
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    OpenNotebookError,
)
from open_notebook.ingest import (
    LinkNotAllowedError,
    ingest_source,
    require_public_link,
)
from open_notebook.observability.destinations import host_from_url
from open_notebook.scheduler import store as schedule_store
from open_notebook.scheduler.spec import MAX_INTERVAL_MINUTES, MIN_INTERVAL_MINUTES
from open_notebook.utils.encryption import decrypt_value, encrypt_value
from open_notebook.utils.url_validation import validate_url
from open_notebook.watchers.folder import collect_folder, resolve_watch_folder
from open_notebook.watchers.rss import collect_rss
from open_notebook.watchers.types import Collected, WatchItem
from open_notebook.watchers.zotero import collect_zotero, validate_zotero_config

WATCHER_KINDS = ("rss", "folder", "zotero")
MAX_ITEMS_LIMIT = 50
Ingest = Callable[..., Awaitable[str]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def validate_watcher_config(kind: str, config: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize the kind-specific settings of a watcher."""
    if kind == "rss":
        url = str(config.get("url") or "").strip()
        if not url:
            raise InvalidInputError("A feed URL is required")
        try:
            await validate_url(url, "RSS feed")
        except ValueError as e:
            raise InvalidInputError(str(e)) from e
        return {"url": url}
    if kind == "folder":
        folder = resolve_watch_folder(str(config.get("path") or ""))
        return {"path": str(folder)}
    if kind == "zotero":
        return validate_zotero_config(config)
    raise InvalidInputError(f"Unknown feed type '{kind}'")


def validate_limits(interval_minutes: int, max_items: int) -> None:
    if not MIN_INTERVAL_MINUTES <= interval_minutes <= MAX_INTERVAL_MINUTES:
        raise InvalidInputError(
            f"Interval must be between {MIN_INTERVAL_MINUTES} and "
            f"{MAX_INTERVAL_MINUTES} minutes"
        )
    if not 1 <= max_items <= MAX_ITEMS_LIMIT:
        raise InvalidInputError(
            f"Items per run must be between 1 and {MAX_ITEMS_LIMIT}"
        )


async def get_watcher(watcher_id: str) -> Dict[str, Any]:
    if not str(watcher_id).startswith("watcher:"):
        raise NotFoundError("Feed not found")
    rows = await repo_query(
        "SELECT * FROM $id", {"id": ensure_record_id(str(watcher_id))}
    )
    if not rows:
        raise NotFoundError("Feed not found")
    return rows[0]


async def list_watchers(notebook_id: str) -> List[Dict[str, Any]]:
    return await repo_query(
        "SELECT * FROM watcher WHERE notebook = $notebook ORDER BY created ASC",
        {"notebook": ensure_record_id(notebook_id)},
    )


async def create_watcher(
    notebook_id: str,
    kind: str,
    name: str,
    config: Dict[str, Any],
    interval_minutes: int = 60,
    max_items: int = 10,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    if kind not in WATCHER_KINDS:
        raise InvalidInputError(f"Unknown feed type '{kind}'")
    validate_limits(interval_minutes, max_items)
    clean = await validate_watcher_config(kind, config)
    if kind == "zotero" and not (api_key or "").strip():
        raise InvalidInputError("A Zotero API key is required")
    now = _now()
    rows = await repo_query(
        "CREATE watcher SET notebook = $notebook, kind = $kind, name = $name, "
        "config = $config, secret = $secret, interval_minutes = $interval, "
        "max_items = $max_items, paused = false, state = {}, "
        "last_status = 'never', created_by = $created_by, created = $now, "
        "updated = $now",
        {
            "notebook": ensure_record_id(notebook_id),
            # Scheduled runs act as the person who made the feed (ADR-045).
            "created_by": acting_user_id(),
            "kind": kind,
            "name": name.strip()[:120] or kind,
            "config": clean,
            "secret": encrypt_value(api_key.strip())
            if api_key and kind == "zotero"
            else None,
            "interval": interval_minutes,
            "max_items": max_items,
            "now": now,
        },
    )
    watcher = rows[0]
    await schedule_store.upsert_schedule(
        "watcher",
        str(watcher["id"]),
        {"kind": "interval", "minutes": interval_minutes},
        run_immediately=True,
    )
    return watcher


async def update_watcher(
    watcher_id: str,
    *,
    name: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
    interval_minutes: Optional[int] = None,
    max_items: Optional[int] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    watcher = await get_watcher(watcher_id)
    interval = (
        interval_minutes
        if interval_minutes is not None
        else watcher["interval_minutes"]
    )
    cap = max_items if max_items is not None else watcher["max_items"]
    validate_limits(int(interval), int(cap))
    new_config = watcher.get("config") or {}
    state = watcher.get("state") or {}
    if config is not None:
        clean = await validate_watcher_config(watcher["kind"], config)
        if clean != new_config:
            # Pointing the feed somewhere else invalidates its sync position.
            state = {}
        new_config = clean
    secret = watcher.get("secret")
    if api_key and api_key.strip() and watcher["kind"] == "zotero":
        secret = encrypt_value(api_key.strip())
    rows = await repo_query(
        "UPDATE $id SET name = $name, config = $config, state = $state, "
        "secret = $secret, interval_minutes = $interval, max_items = $max_items, "
        "updated = $now RETURN AFTER",
        {
            "id": ensure_record_id(str(watcher["id"])),
            "name": (name.strip()[:120] if name and name.strip() else watcher["name"]),
            "config": new_config,
            "state": state,
            "secret": secret,
            "interval": int(interval),
            "max_items": int(cap),
            "now": _now(),
        },
    )
    if interval_minutes is not None and int(interval) != int(
        watcher["interval_minutes"]
    ):
        await schedule_store.upsert_schedule(
            "watcher",
            str(watcher["id"]),
            {"kind": "interval", "minutes": int(interval)},
            enabled=not watcher.get("paused"),
        )
    return rows[0]


async def set_watcher_paused(watcher_id: str, paused: bool) -> Dict[str, Any]:
    watcher = await get_watcher(watcher_id)
    rows = await repo_query(
        "UPDATE $id SET paused = $paused, updated = $now RETURN AFTER",
        {
            "id": ensure_record_id(str(watcher["id"])),
            "paused": paused,
            "now": _now(),
        },
    )
    if await schedule_store.get_schedule_for(str(watcher["id"])):
        await schedule_store.set_schedule_enabled(str(watcher["id"]), not paused)
    else:
        await schedule_store.upsert_schedule(
            "watcher",
            str(watcher["id"]),
            {"kind": "interval", "minutes": int(watcher["interval_minutes"])},
            enabled=not paused,
        )
    return rows[0]


async def delete_watcher(watcher_id: str) -> None:
    """Delete a feed and its bookkeeping. Sources it added are kept."""
    watcher = await get_watcher(watcher_id)
    record = ensure_record_id(str(watcher["id"]))
    await schedule_store.delete_schedule_for(str(watcher["id"]))
    await repo_query("DELETE watcher_item WHERE watcher = $id", {"id": record})
    await repo_query("DELETE $id", {"id": record})


async def delete_notebook_watchers(notebook_id: str) -> None:
    for watcher in await list_watchers(notebook_id):
        await delete_watcher(str(watcher["id"]))


async def seen_external_ids(watcher_id: str, external_ids: List[str]) -> Set[str]:
    if not external_ids:
        return set()
    rows = await repo_query(
        "SELECT VALUE external_id FROM watcher_item WHERE watcher = $watcher "
        "AND external_id IN $ids",
        {"watcher": ensure_record_id(watcher_id), "ids": external_ids},
    )
    return {str(row) for row in rows}


async def record_item(
    watcher_id: str, item: WatchItem, source_id: Optional[str] = None
) -> bool:
    """Record an item as handled. Returns False when it already was.

    INSERT IGNORE on the unique (watcher, external_id) index: if two runs of
    the same watcher overlap, the second one loses here and adds nothing.
    """
    rows = await repo_query(
        "INSERT IGNORE INTO watcher_item { watcher: $watcher, "
        "external_id: $external_id, source: $source, title: $title, url: $url }",
        {
            "watcher": ensure_record_id(watcher_id),
            "external_id": item.external_id,
            "source": ensure_record_id(source_id) if source_id else None,
            "title": (item.title or None),
            "url": item.url,
        },
    )
    return bool(rows)


async def _collect(
    watcher: Dict[str, Any], client: Optional[httpx.AsyncClient]
) -> Collected:
    watcher_id = str(watcher["id"])

    async def seen(ids: List[str]) -> Set[str]:
        return await seen_external_ids(watcher_id, ids)

    kind = watcher["kind"]
    config = watcher.get("config") or {}
    state = watcher.get("state") or {}
    max_items = int(watcher.get("max_items") or 10)
    if kind == "rss":
        return await collect_rss(config, state, max_items, seen, client)
    if kind == "folder":
        return await collect_folder(config, state, max_items, seen, client)
    if kind == "zotero":
        api_key = decrypt_value(watcher["secret"]) if watcher.get("secret") else ""
        return await collect_zotero(
            config, state, max_items, seen, client, api_key=api_key
        )
    raise InvalidInputError(f"Unknown feed type '{kind}'")


def _feed_host(watcher: Dict[str, Any]) -> Optional[str]:
    """The host the user pointed this feed at, if it has one."""
    return host_from_url(str((watcher.get("config") or {}).get("url") or ""))


def _item_origin(watcher: Optional[Dict[str, Any]], item: WatchItem) -> Dict[str, Any]:
    """Where a feed item came from, stored on its source for re-sync."""
    kind = str((watcher or {}).get("kind") or "rss")
    origin: Dict[str, Any] = {
        "kind": {"rss": "feed"}.get(kind, kind),
        "watcher": str((watcher or {}).get("id") or ""),
        "external_id": item.external_id,
    }
    if item.url:
        origin["url"] = item.url
    return origin


async def _add_item(
    notebook_id: str,
    item: WatchItem,
    ingest: Ingest,
    feed_host: Optional[str] = None,
    watcher: Optional[Dict[str, Any]] = None,
) -> str:
    """Add one item. Its link must be public unless it is on the feed's own host.

    The feed's author chooses the links in it. A feed on the user's own
    network (they chose that host) may link to pages on that same host; any
    other link must point at the public internet.
    """
    origin = _item_origin(watcher, item)
    if item.fetch is not None:
        file_path = await item.fetch()
        if file_path:
            return await ingest(
                notebook_id, file_path=file_path, title=item.title, origin=origin
            )
    if item.url:
        if feed_host and host_from_url(item.url) == feed_host:
            return await ingest(
                notebook_id, url=item.url, title=item.title, origin=origin
            )
        await require_public_link(item.url)
        return await ingest(
            notebook_id,
            url=item.url,
            title=item.title,
            public_only=True,
            origin=origin,
        )
    raise InvalidInputError("The item has no file and no link")


async def run_watcher(
    watcher_id: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    ingest: Ingest = ingest_source,
    force: bool = False,
) -> Dict[str, Any]:
    """Run one sync of a watcher. Never raises for a feed-level failure.

    The outcome is stored on the watcher (``last_status``, ``last_error``) so
    the notebook panel can show it. ``force`` runs a paused watcher ("Run
    now").
    """
    watcher = await get_watcher(watcher_id)
    watcher_id = str(watcher["id"])
    if watcher.get("paused") and not force:
        return {"status": "paused", "added": 0, "errors": []}

    notebook_id = str(watcher["notebook"])
    if not await repo_query(
        "SELECT VALUE id FROM notebook WHERE id = $id",
        {"id": ensure_record_id(notebook_id)},
    ):
        # The notebook was deleted: its feeds go with it.
        await delete_watcher(watcher_id)
        return {"status": "deleted", "added": 0, "errors": []}
    added = 0
    errors: List[str] = []
    notes: List[str] = []
    state = watcher.get("state") or {}
    status = "ok"
    try:
        collected = await _collect(watcher, client)
        notes = list(collected.notes)
        for seen_only in collected.mark_seen:
            await record_item(watcher_id, seen_only)
        for item in collected.items:
            try:
                # Claim the item first: a concurrent run loses here.
                if not await record_item(watcher_id, item):
                    continue
                try:
                    source_id = await _add_item(
                        notebook_id, item, ingest, _feed_host(watcher), watcher
                    )
                except LinkNotAllowedError as e:
                    # Permanent: keep the item marked as handled, so the feed
                    # moves on instead of retrying it on every run.
                    label = item.title or item.external_id
                    logger.warning(f"Feed {watcher_id}: skipped '{label}': {e}")
                    notes.append(f"Skipped {label}: {e}"[:300])
                    continue
                except Exception:
                    await repo_query(
                        "DELETE watcher_item WHERE watcher = $watcher "
                        "AND external_id = $external_id",
                        {
                            "watcher": ensure_record_id(watcher_id),
                            "external_id": item.external_id,
                        },
                    )
                    raise
                await repo_query(
                    "UPDATE watcher_item SET source = $source WHERE "
                    "watcher = $watcher AND external_id = $external_id",
                    {
                        "watcher": ensure_record_id(watcher_id),
                        "external_id": item.external_id,
                        "source": ensure_record_id(source_id),
                    },
                )
                added += 1
            except Exception as e:
                label = item.title or item.external_id
                logger.warning(f"Feed {watcher_id}: could not add '{label}': {e}")
                errors.append(f"{label}: {e}"[:300])
        if errors:
            # Keep the previous sync position so the failed items are retried.
            status = "partial" if added else "error"
        else:
            state = collected.state
    except OpenNotebookError as e:
        status = "error"
        errors.append(str(e)[:300])
    except Exception as e:
        logger.exception(f"Feed {watcher_id} failed")
        status = "error"
        errors.append(f"Unexpected error: {e}"[:300])

    message_parts = errors[:3] + notes[:2]
    await repo_query(
        "UPDATE $id SET state = $state, last_run_at = $now, last_status = $status, "
        "last_error = $error, last_added = $added, total_added += $added, "
        "updated = $now",
        {
            "id": ensure_record_id(watcher_id),
            "state": state,
            "now": _now(),
            "status": status,
            "error": " | ".join(message_parts) if message_parts else None,
            "added": added,
        },
    )
    return {"status": status, "added": added, "errors": errors}
