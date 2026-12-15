"""Connector records, per-notebook syncs, and the sync run (ADR-035).

Credentials are kept as one encrypted JSON string in ``connector.secret``
(the same Fernet encryption as provider credentials) and never leave this
module except to the service they belong to.
"""

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx
from loguru import logger

from open_notebook.connectors import oauth
from open_notebook.connectors.base import Connector, FetchedContent, RemoteItem
from open_notebook.connectors.registry import CONNECTOR_TYPES, connector_class
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    OpenNotebookError,
)
from open_notebook.ingest import ingest_source
from open_notebook.scheduler import store as schedule_store
from open_notebook.scheduler.spec import MAX_INTERVAL_MINUTES, MIN_INTERVAL_MINUTES
from open_notebook.utils.encryption import (
    decrypt_value,
    encrypt_value,
    require_private_encryption_key,
)

Ingest = Callable[..., Awaitable[str]]
MAX_ITEMS_LIMIT = 500
# Settings whose change sends the stored credentials somewhere else: the
# credentials must then be entered again (ADR-027).
_ADDRESS_FIELDS = ("base_url", "api_url", "tenant", "deployment")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _decrypt(row: Dict[str, Any]) -> Dict[str, Any]:
    if not row.get("secret"):
        return {}
    try:
        return json.loads(decrypt_value(str(row["secret"])))
    except Exception as e:
        logger.error(f"Could not decrypt the credentials of {row.get('id')}: {e}")
        raise InvalidInputError(
            "The stored credentials of this connector cannot be read (was the "
            "encryption key changed?). Enter them again."
        ) from e


def _encrypt(secrets: Dict[str, Any]) -> Optional[str]:
    if not secrets:
        return None
    require_private_encryption_key()
    return encrypt_value(json.dumps(secrets))


async def get_connector(connector_id: str) -> Dict[str, Any]:
    if not str(connector_id).startswith("connector:"):
        raise NotFoundError("Connector not found")
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(connector_id)})
    if not rows:
        raise NotFoundError("Connector not found")
    return rows[0]


async def list_connectors() -> List[Dict[str, Any]]:
    return await repo_query("SELECT * FROM connector ORDER BY created ASC")


def secret_presence(row: Dict[str, Any]) -> Dict[str, bool]:
    """Which secret fields are set, without their values."""
    cls = CONNECTOR_TYPES.get(str(row.get("type")))
    if cls is None or not row.get("secret"):
        return {}
    try:
        secrets = _decrypt(row)
    except InvalidInputError:
        return {}
    presence = {spec.name: bool(secrets.get(spec.name)) for spec in cls.secret_fields}
    if cls.auth == "oauth":
        presence["authorized"] = bool(
            secrets.get("refresh_token") or secrets.get("access_token")
        )
    return presence


def build(row: Dict[str, Any], client: Optional[httpx.AsyncClient] = None) -> Connector:
    cls = connector_class(str(row.get("type")))
    connector_id = str(row["id"])

    async def save(secrets: Dict[str, Any]) -> None:
        await repo_query(
            "UPDATE $id SET secret = $secret, updated = $now",
            {
                "id": ensure_record_id(connector_id),
                "secret": _encrypt(secrets),
                "now": _now(),
            },
        )

    return cls(row.get("config") or {}, _decrypt(row), client=client, save_secrets=save)


async def create_connector(
    kind: str,
    name: str,
    config: Dict[str, Any],
    secrets: Dict[str, Any],
    created_by: Optional[str] = None,
) -> Dict[str, Any]:
    cls = connector_class(kind)
    clean_config = await cls.validate_config(config or {})
    clean_secrets = cls.validate_secrets(secrets or {})
    rows = await repo_query(
        "CREATE connector SET type = $type, name = $name, config = $config, "
        "secret = $secret, status = $status, created_by = $created_by, "
        "created = $now, updated = $now",
        {
            "type": kind,
            "name": (name or "").strip()[:120] or cls.label,
            "config": clean_config,
            "secret": _encrypt(clean_secrets),
            "status": "needs_auth" if cls.auth == "oauth" else "new",
            "created_by": created_by,
            "now": _now(),
        },
    )
    return rows[0]


async def update_connector(
    connector_id: str,
    *,
    name: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
    secrets: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    row = await get_connector(connector_id)
    cls = connector_class(str(row["type"]))
    stored = _decrypt(row)
    new_config = row.get("config") or {}
    status = row.get("status") or "new"
    typed_secrets = {
        key: value
        for key, value in (secrets or {}).items()
        if isinstance(value, str) and value.strip()
    }
    if config is not None:
        clean = await cls.validate_config(config)
        moved = any(clean.get(f) != new_config.get(f) for f in _ADDRESS_FIELDS)
        if moved and stored and not typed_secrets:
            raise InvalidInputError(
                "Enter the credentials again when you change the address: saved "
                "credentials are not sent to a new address."
            )
        if moved and cls.auth == "oauth":
            stored = {
                k: v for k, v in stored.items() if k in ("client_id", "client_secret")
            }
            status = "needs_auth"
        new_config = clean
    merged = (
        cls.validate_secrets(typed_secrets, stored) if (typed_secrets or stored) else {}
    )
    if (
        typed_secrets
        and cls.auth == "oauth"
        and (typed_secrets.get("client_id") not in (None, stored.get("client_id")))
    ):
        # A different OAuth app: the old tokens belong to the old one.
        merged = {
            k: v for k, v in merged.items() if k in ("client_id", "client_secret")
        }
        status = "needs_auth"
    rows = await repo_query(
        "UPDATE $id SET name = $name, config = $config, secret = $secret, "
        "status = $status, updated = $now RETURN AFTER",
        {
            "id": ensure_record_id(str(row["id"])),
            "name": (name.strip()[:120] if name and name.strip() else row["name"]),
            "config": new_config,
            "secret": _encrypt(merged),
            "status": status,
            "now": _now(),
        },
    )
    return rows[0]


async def delete_connector(connector_id: str) -> None:
    """Delete a connector and its syncs. Sources it added are kept."""
    row = await get_connector(connector_id)
    for sync in await repo_query(
        "SELECT id FROM connector_sync WHERE connector = $id",
        {"id": ensure_record_id(str(row["id"]))},
    ):
        await delete_sync(str(sync["id"]))
    await repo_query("DELETE $id", {"id": ensure_record_id(str(row["id"]))})


async def _set_status(
    connector_id: str,
    status: str,
    error: Optional[str] = None,
    account: Optional[str] = None,
) -> None:
    values: Dict[str, Any] = {"status": status, "last_error": error, "updated": _now()}
    if account is not None:
        values["account"] = account[:200]
    await repo_query(
        "UPDATE $id MERGE $values",
        {"id": ensure_record_id(connector_id), "values": values},
    )


async def test_connector(
    connector_id: str, client: Optional[httpx.AsyncClient] = None
) -> Dict[str, Any]:
    row = await get_connector(connector_id)
    try:
        account = await build(row, client).test()
    except OpenNotebookError as e:
        await _set_status(str(row["id"]), "error", str(e)[:300])
        raise
    await _set_status(str(row["id"]), "ok", None, account)
    return {"ok": True, "account": account}


def _oauth_provider(row: Dict[str, Any]) -> oauth.OAuthProvider:
    connector = build(row)
    provider = getattr(connector, "oauth_provider", None)
    if connector.auth != "oauth" or provider is None:
        raise InvalidInputError("This connector does not use OAuth")
    return provider()


async def oauth_start(connector_id: str, redirect_uri: str) -> str:
    row = await get_connector(connector_id)
    provider = _oauth_provider(row)
    secrets = _decrypt(row)
    url = oauth.start_authorization(provider, str(row["id"]), secrets, redirect_uri)
    await repo_query(
        "UPDATE $id SET secret = $secret, updated = $now",
        {
            "id": ensure_record_id(str(row["id"])),
            "secret": _encrypt(secrets),
            "now": _now(),
        },
    )
    return url


async def oauth_complete(
    state: str, code: str, client: Optional[httpx.AsyncClient] = None
) -> Dict[str, Any]:
    row = await get_connector(oauth.connector_key_from_state(state))
    provider = _oauth_provider(row)
    secrets = _decrypt(row)
    try:
        await oauth.complete_authorization(
            provider, secrets, state, code, client=client
        )
    finally:
        # The state is single-use: store the secrets without it either way.
        await repo_query(
            "UPDATE $id SET secret = $secret, updated = $now",
            {
                "id": ensure_record_id(str(row["id"])),
                "secret": _encrypt(secrets),
                "now": _now(),
            },
        )
    result = await test_connector(str(row["id"]), client=client)
    return {"connector_id": str(row["id"]), **result}


async def browse(
    connector_id: str,
    parent: Optional[str] = None,
    query: Optional[str] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> List[Dict[str, Any]]:
    row = await get_connector(connector_id)
    entries = await build(row, client).browse(
        parent or None, (query or "").strip() or None
    )
    return [entry.__dict__ for entry in entries]


# --- syncs ---------------------------------------------------------------------


def _validate_limits(interval_minutes: int, max_items: int) -> None:
    if not MIN_INTERVAL_MINUTES <= interval_minutes <= MAX_INTERVAL_MINUTES:
        raise InvalidInputError(
            f"Interval must be between {MIN_INTERVAL_MINUTES} and "
            f"{MAX_INTERVAL_MINUTES} minutes"
        )
    if not 1 <= max_items <= MAX_ITEMS_LIMIT:
        raise InvalidInputError(
            f"Items per run must be between 1 and {MAX_ITEMS_LIMIT}"
        )


async def get_sync(sync_id: str) -> Dict[str, Any]:
    if not str(sync_id).startswith("connector_sync:"):
        raise NotFoundError("Connector sync not found")
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(sync_id)})
    if not rows:
        raise NotFoundError("Connector sync not found")
    return rows[0]


async def list_syncs(notebook_id: str) -> List[Dict[str, Any]]:
    return await repo_query(
        "SELECT * FROM connector_sync WHERE notebook = $notebook ORDER BY created ASC",
        {"notebook": ensure_record_id(notebook_id)},
    )


async def create_sync(
    notebook_id: str,
    connector_id: str,
    selection: Dict[str, Any],
    *,
    name: Optional[str] = None,
    auto_sync: bool = True,
    interval_minutes: int = 360,
    max_items: int = 50,
    created_by: Optional[str] = None,
) -> Dict[str, Any]:
    row = await get_connector(connector_id)
    cls = connector_class(str(row["type"]))
    _validate_limits(interval_minutes, max_items)
    clean = cls.validate_selection(selection or {})
    rows = await repo_query(
        "CREATE connector_sync SET connector = $connector, notebook = $notebook, "
        "name = $name, selection = $selection, auto_sync = $auto_sync, "
        "interval_minutes = $interval, max_items = $max_items, state = {}, "
        "last_status = 'never', created_by = $created_by, created = $now, updated = $now",
        {
            "connector": ensure_record_id(str(row["id"])),
            "notebook": ensure_record_id(notebook_id),
            "name": (name or "").strip()[:120] or row.get("name") or cls.label,
            "selection": clean,
            "auto_sync": auto_sync,
            "interval": interval_minutes,
            "max_items": max_items,
            "created_by": created_by,
            "now": _now(),
        },
    )
    sync = rows[0]
    if auto_sync:
        await schedule_store.upsert_schedule(
            "connector_sync",
            str(sync["id"]),
            {"kind": "interval", "minutes": interval_minutes},
        )
    return sync


async def update_sync(
    sync_id: str,
    *,
    name: Optional[str] = None,
    selection: Optional[Dict[str, Any]] = None,
    auto_sync: Optional[bool] = None,
    interval_minutes: Optional[int] = None,
    max_items: Optional[int] = None,
) -> Dict[str, Any]:
    sync = await get_sync(sync_id)
    row = await get_connector(str(sync["connector"]))
    cls = connector_class(str(row["type"]))
    interval = int(
        interval_minutes if interval_minutes is not None else sync["interval_minutes"]
    )
    cap = int(max_items if max_items is not None else sync["max_items"])
    _validate_limits(interval, cap)
    new_selection = (
        cls.validate_selection(selection)
        if selection is not None
        else sync["selection"]
    )
    auto = sync["auto_sync"] if auto_sync is None else bool(auto_sync)
    rows = await repo_query(
        "UPDATE $id SET name = $name, selection = $selection, auto_sync = $auto, "
        "interval_minutes = $interval, max_items = $max_items, updated = $now RETURN AFTER",
        {
            "id": ensure_record_id(str(sync["id"])),
            "name": (name.strip()[:120] if name and name.strip() else sync["name"]),
            "selection": new_selection,
            "auto": auto,
            "interval": interval,
            "max_items": cap,
            "now": _now(),
        },
    )
    if auto:
        await schedule_store.upsert_schedule(
            "connector_sync", str(sync["id"]), {"kind": "interval", "minutes": interval}
        )
    else:
        await schedule_store.delete_schedule_for(str(sync["id"]))
    return rows[0]


async def delete_sync(sync_id: str) -> None:
    """Delete a sync and its bookkeeping. Sources it added are kept."""
    sync = await get_sync(sync_id)
    record = ensure_record_id(str(sync["id"]))
    await schedule_store.delete_schedule_for(str(sync["id"]))
    await repo_query("DELETE connector_item WHERE sync = $id", {"id": record})
    await repo_query("DELETE $id", {"id": record})


async def _known_items(sync_id: str) -> Dict[str, Dict[str, Any]]:
    rows = await repo_query(
        "SELECT external_id, version, source FROM connector_item WHERE sync = $sync",
        {"sync": ensure_record_id(sync_id)},
    )
    return {str(row["external_id"]): row for row in rows or []}


async def _claim_item(sync_id: str, item: RemoteItem) -> bool:
    rows = await repo_query(
        "INSERT IGNORE INTO connector_item { sync: $sync, external_id: $external_id, "
        "title: $title, version: NONE }",
        {
            "sync": ensure_record_id(sync_id),
            "external_id": item.external_id,
            "title": item.title[:300] or None,
        },
    )
    return bool(rows)


async def _set_item(
    sync_id: str, external_id: str, source_id: Optional[str], version: Optional[str]
) -> None:
    await repo_query(
        "UPDATE connector_item SET source = $source, version = $version, updated = $now "
        "WHERE sync = $sync AND external_id = $external_id",
        {
            "sync": ensure_record_id(sync_id),
            "external_id": external_id,
            "source": ensure_record_id(source_id) if source_id else None,
            "version": version,
            "now": _now(),
        },
    )


async def _ingest_fetched(
    notebook_id: str,
    fetched: FetchedContent,
    origin: Dict[str, Any],
    ingest: Ingest,
) -> str:
    if fetched.file_path:
        return await ingest(
            notebook_id, file_path=fetched.file_path, title=fetched.title, origin=origin
        )
    if fetched.text and fetched.text.strip():
        return await ingest(
            notebook_id, content=fetched.text, title=fetched.title, origin=origin
        )
    raise InvalidInputError(f"'{fetched.title}' has no content")


async def run_sync(
    sync_id: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
    ingest: Ingest = ingest_source,
    extract: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Import new items and re-sync changed ones. Never raises for a
    service-level failure: the outcome is stored on the sync."""
    sync = await get_sync(sync_id)
    sync_id = str(sync["id"])
    notebook_id = str(sync["notebook"])
    if not await repo_query(
        "SELECT VALUE id FROM notebook WHERE id = $id",
        {"id": ensure_record_id(notebook_id)},
    ):
        await delete_sync(sync_id)
        return {"status": "deleted", "added": 0, "updated": 0, "errors": []}
    row = await get_connector(str(sync["connector"]))
    added = 0
    updated = 0
    errors: List[str] = []
    status = "ok"
    try:
        connector = build(row, client)
        connector.selection = dict(sync.get("selection") or {})
        items = await connector.list_items(connector.selection)
        known = await _known_items(sync_id)
        cap = int(sync.get("max_items") or 50)
        fresh = [item for item in items if item.external_id not in known][:cap]
        changed = [
            item
            for item in items
            if item.external_id in known
            and known[item.external_id].get("source")
            and item.version
            and item.version != known[item.external_id].get("version")
        ][:cap]
        origin_base = {
            "kind": "connector",
            "connector": str(row["id"]),
            "sync": sync_id,
        }
        for item in fresh:
            label = item.title or item.external_id
            if not await _claim_item(sync_id, item):
                continue
            try:
                fetched = await connector.fetch(item)
                origin = {**origin_base, "external_id": item.external_id}
                if item.extra.get("repo"):
                    origin["repo"] = item.extra["repo"]
                source_id = await _ingest_fetched(notebook_id, fetched, origin, ingest)
                await _set_item(
                    sync_id,
                    item.external_id,
                    source_id,
                    fetched.version or item.version,
                )
                await repo_query(
                    "UPDATE $id SET remote_version = $version",
                    {
                        "id": ensure_record_id(source_id),
                        "version": fetched.version or item.version,
                    },
                )
                added += 1
            except Exception as e:
                await repo_query(
                    "DELETE connector_item WHERE sync = $sync AND external_id = $external_id",
                    {
                        "sync": ensure_record_id(sync_id),
                        "external_id": item.external_id,
                    },
                )
                logger.warning(
                    f"Connector sync {sync_id}: could not add '{label}': {e}"
                )
                errors.append(f"{label}: {e}"[:300])
        for item in changed:
            source_id = str(known[item.external_id]["source"])
            try:
                fetched = await connector.fetch(item)
                if await apply_fetched(source_id, fetched, extract=extract):
                    updated += 1
                await _set_item(
                    sync_id,
                    item.external_id,
                    source_id,
                    fetched.version or item.version,
                )
            except NotFoundError:
                # The user deleted the source: forget it, do not add it again.
                await _set_item(sync_id, item.external_id, None, item.version)
            except Exception as e:
                logger.warning(
                    f"Connector sync {sync_id}: could not update '{item.title}': {e}"
                )
                errors.append(f"{item.title}: {e}"[:300])
        if errors:
            status = "partial" if (added or updated) else "error"
        await _set_status(str(row["id"]), "ok")
    except OpenNotebookError as e:
        status = "error"
        errors.append(str(e)[:300])
        await _set_status(str(row["id"]), "error", str(e)[:300])
    except Exception as e:
        logger.exception(f"Connector sync {sync_id} failed")
        status = "error"
        errors.append(f"Unexpected error: {e}"[:300])

    await repo_query(
        "UPDATE $id SET last_sync_at = $now, last_status = $status, last_error = $error, "
        "last_added = $added, last_updated = $updated, total_added += $added, updated = $now",
        {
            "id": ensure_record_id(sync_id),
            "now": _now(),
            "status": status,
            "error": " | ".join(errors[:3]) if errors else None,
            "added": added,
            "updated": updated,
        },
    )
    await repo_query(
        "UPDATE $id SET last_sync_at = $now",
        {"id": ensure_record_id(str(row["id"])), "now": _now()},
    )
    return {"status": status, "added": added, "updated": updated, "errors": errors}


async def apply_fetched(
    source_id: str,
    fetched: FetchedContent,
    *,
    extract: Optional[Callable[..., Any]] = None,
) -> bool:
    """Put freshly fetched connector content into an existing source."""
    from open_notebook.resync import apply_new_text, default_extract

    metadata: Dict[str, Any] = {}
    if fetched.text is not None:
        text = fetched.text
    elif fetched.file_path:
        text, metadata = await (extract or default_extract)(
            {"file_path": fetched.file_path, "delete_source": True}
        )
    else:
        raise InvalidInputError("Nothing was fetched")
    return await apply_new_text(
        source_id,
        text,
        metadata=metadata,
        remote={"remote_version": fetched.version},
    )


async def refresh_source(
    source: Dict[str, Any],
    origin: Dict[str, Any],
    *,
    extract: Optional[Callable[..., Any]] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """Re-sync one connector source ("Check for updates")."""
    row = await get_connector(str(origin.get("connector") or ""))
    connector = build(row, client)
    sync_id = str(origin.get("sync") or "")
    if sync_id:
        try:
            connector.selection = dict((await get_sync(sync_id)).get("selection") or {})
        except NotFoundError:
            pass
    if origin.get("repo"):
        connector.selection.setdefault("repo", origin["repo"])
    external_id = str(origin.get("external_id") or "")
    version = await connector.item_version(external_id)
    if version and version == source.get("remote_version"):
        from open_notebook.resync import _record_check

        await _record_check(str(source["id"]), "unchanged")
        return {"status": "unchanged"}
    fetched = await connector.fetch(
        RemoteItem(
            external_id=external_id,
            title=str(source.get("title") or ""),
            version=version,
        )
    )
    changed = await apply_fetched(str(source["id"]), fetched, extract=extract)
    if sync_id:
        await _set_item(
            sync_id, external_id, str(source["id"]), fetched.version or version
        )
    return {"status": "updated" if changed else "unchanged"}


def describe_types() -> List[Dict[str, Any]]:
    return [cls.describe() for cls in CONNECTOR_TYPES.values()]


async def submit_sync(sync_id: str) -> Optional[str]:
    from surreal_commands import submit_command

    import commands.ingestion_commands  # noqa: F401  (registers the command)

    command_id = await asyncio.to_thread(
        submit_command,
        "open_notebook",
        "run_connector_sync",
        {"sync_id": sync_id, "trigger": "manual"},
    )
    return str(command_id) if command_id else None
