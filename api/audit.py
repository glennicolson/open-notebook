"""
The audit log (ADR-030).

An append-only record of security-relevant actions in ``audit_event``
(migration 45): sign-ins and failed sign-ins, sign-outs, changes to users and
roles, sharing and share links, access keys (created, first use each day,
revoked), credentials, backups and restores, the privacy switch and settings.

The API only ever adds rows. The one deletion is the retention purge: rows
older than the retention setting (``auth_settings:main.audit_retention_days``,
default 365) are removed at most once an hour. Admins read the log in
Settings > Audit log (``GET /api/audit``, CSV export).

Never store a secret here: no password, token, key or code, only what
happened, who did it and to what.

``record()`` never raises: an audit failure is logged and the action goes on,
so an outage of the log cannot lock anyone out.
"""

import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from fastapi import Request
from loguru import logger

from api.login_rate_limit import client_key
from api.principal import Principal, principal_from_scope
from open_notebook.database.repository import repo_query

DEFAULT_RETENTION_DAYS = 365
MIN_RETENTION_DAYS = 7
MAX_RETENTION_DAYS = 3650
PURGE_INTERVAL_SECONDS = 3600.0

# Event names. Kept in one place so the admin page can offer them as filters.
EVENTS = (
    "auth.sign_in",
    "auth.sign_in_failed",
    "auth.sign_out",
    "auth.sign_out_everywhere",
    "auth.password_changed",
    "auth.setup",
    "auth.second_step_changed",
    "user.created",
    "user.updated",
    "user.deleted",
    "user.setup_code",
    "user.signed_out",
    "notebook.shared",
    "notebook.unshared",
    "notebook.owner_changed",
    "share_link.created",
    "share_link.revoked",
    "access_key.created",
    "access_key.used",
    "access_key.revoked",
    "credential.changed",
    "backup.created",
    "backup.deleted",
    "backup.restored",
    "privacy.changed",
    "settings.changed",
    "oidc.changed",
    "audit.retention_changed",
)

_last_purge = 0.0

# Tests collect events here instead of writing them (tests/conftest.py).
_sink: Optional[Callable[[Dict[str, Any]], None]] = None


def set_sink(sink: Optional[Callable[[Dict[str, Any]], None]]) -> None:
    global _sink
    _sink = sink


def _via(principal: Optional[Principal]) -> Optional[str]:
    if principal is None:
        return None
    if principal.is_access_key:
        return f"access_key:{principal.key_id}"
    return principal.kind


async def record(
    event: str,
    *,
    principal: Optional[Principal] = None,
    request: Optional[Request] = None,
    target: Optional[str] = None,
    outcome: str = "success",
    detail: Optional[Dict[str, Any]] = None,
    actor_name: Optional[str] = None,
) -> None:
    """Append one event. Never raises."""
    if principal is None and request is not None:
        principal = principal_from_scope(request)
    row = {
        "event": event,
        "outcome": outcome,
        "actor": principal.user_id if principal else None,
        "actor_name": actor_name or (principal.audit_name if principal else None),
        "via": _via(principal),
        "target": target,
        "client": client_key(request) if request is not None else None,
        "detail": detail or None,
    }
    if _sink is not None:
        _sink(row)
        return
    try:
        await repo_query(
            "CREATE audit_event SET event = $event, outcome = $outcome, "
            "actor = $actor, actor_name = $actor_name, via = $via, "
            "target = $target, client = $client, detail = $detail RETURN NONE",
            row,
        )
    except Exception as e:
        logger.warning(f"Could not write to the audit log ({event}): {e}")
        return
    await _purge_now_and_then()


async def get_retention_days() -> int:
    try:
        rows = await repo_query(
            "SELECT VALUE audit_retention_days FROM type::thing('auth_settings', 'main')"
        )
    except Exception:
        return DEFAULT_RETENTION_DAYS
    value = rows[0] if rows else None
    return value if isinstance(value, int) and value > 0 else DEFAULT_RETENTION_DAYS


async def set_retention_days(days: int) -> int:
    from open_notebook.exceptions import InvalidInputError

    if not MIN_RETENTION_DAYS <= days <= MAX_RETENTION_DAYS:
        raise InvalidInputError(
            f"Keep the log between {MIN_RETENTION_DAYS} and {MAX_RETENTION_DAYS} days."
        )
    await repo_query(
        "UPSERT type::thing('auth_settings', 'main') SET audit_retention_days = $days",
        {"days": days},
    )
    await purge()
    return days


async def purge() -> None:
    days = await get_retention_days()
    await repo_query(
        "DELETE audit_event WHERE at < time::now() - <duration>$age RETURN NONE",
        {"age": f"{days}d"},
    )


async def _purge_now_and_then() -> None:
    global _last_purge
    now = time.monotonic()
    if now - _last_purge < PURGE_INTERVAL_SECONDS:
        return
    _last_purge = now
    try:
        await purge()
    except Exception as e:
        logger.warning(f"Could not purge old audit events: {e}")


def _as_utc(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def list_events(
    *,
    event: Optional[str] = None,
    actor: Optional[str] = None,
    outcome: Optional[str] = None,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    limit: int = 100,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """Newest first, filtered. ``event`` may end in ``.`` for a family."""
    where = ["true"]
    params: Dict[str, Any] = {
        "limit": max(1, min(limit, 10_000)),
        "offset": max(0, offset),
    }
    if event:
        if event.endswith("."):
            where.append("string::starts_with(event, $event)")
        else:
            where.append("event = $event")
        params["event"] = event
    if actor:
        where.append("(actor = $actor OR actor_name = $actor)")
        params["actor"] = actor
    if outcome:
        where.append("outcome = $outcome")
        params["outcome"] = outcome
    if since:
        where.append("at >= $since")
        params["since"] = since
    if until:
        where.append("at <= $until")
        params["until"] = until
    rows = await repo_query(
        f"SELECT * FROM audit_event WHERE {' AND '.join(where)} "
        "ORDER BY at DESC LIMIT $limit START $offset",
        params,
    )
    events = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        events.append(
            {
                "id": str(row.get("id")),
                "at": _as_utc(row.get("at")),
                "event": row.get("event"),
                "outcome": row.get("outcome") or "success",
                "actor": row.get("actor"),
                "actor_name": row.get("actor_name"),
                "via": row.get("via"),
                "target": row.get("target"),
                "client": row.get("client"),
                "detail": row.get("detail")
                if isinstance(row.get("detail"), dict)
                else None,
            }
        )
    return events
