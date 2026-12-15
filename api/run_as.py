"""
Who background work acts for (ADR-045).

A request carries its caller in a context variable that the auth middleware
sets (``api.principal``), and every permission check and library search
reads it (ADR-042). Work that runs without a request (the scheduler's jobs in
the worker, webhook deliveries, the Telegram bot) used to have no caller, and
"no caller" means "no limit". This module gives that work a caller:

- ``principal_for_user(user_id)``: the caller a user account stands for, as if
  they had signed in. A disabled or deleted account is refused
  (``JobRefusedError``), so a job of someone who left stops instead of
  running with nobody's limits.
- ``job_principal(created_by)``: the caller of a job. Jobs made before
  accounts existed (``created_by`` empty) run as the admin: the oldest
  enabled admin account, else the configured login. With no login at all,
  everyone is admin and so is the job.
- ``run_as(created_by, notebook_id=..., needed=...)``: an async context
  manager that sets the caller for the block (``use_principal``) and,
  given a notebook, first checks the caller still has ``needed`` on it.

Importing this module also imports ``api.permissions``, which registers the
resolver ``open_notebook.access`` asks; the worker gets it through
``commands/__init__.py``.
"""

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, Optional

from loguru import logger

from api import permissions  # noqa: F401  (registers the search scope resolver)
from api.principal import (
    ENVIRONMENT_PRINCIPAL,
    KIND_USER,
    OPEN_PRINCIPAL,
    ROLE_ADMIN,
    Principal,
    use_principal,
)
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import NotFoundError, PermissionDeniedError

__all__ = [
    "JobRefusedError",
    "principal_for_user",
    "admin_principal",
    "job_principal",
    "run_as",
    "creator_of",
    "record_refusal",
    "job_creator",
    "run_job",
    "may_see_event",
    "webhook_may_receive",
]


class JobRefusedError(PermissionDeniedError):
    """The account a job or bot message acts for may not do it any more."""


async def _login_enabled() -> bool:
    from api.auth_login import get_login_config

    return (await get_login_config()).enabled


def _user_principal(user: Any) -> Principal:
    return Principal(
        kind=KIND_USER,
        role=user.role,
        user_id=user.id,
        username=user.username,
        display_name=user.name,
    )


async def principal_for_user(user_id: str) -> Principal:
    """The caller a user account stands for. Refuses disabled or missing ones."""
    from api import users

    try:
        user = await users.get_user(str(user_id))
    except Exception:
        user = None
    if user is None:
        raise JobRefusedError("The account this runs as no longer exists.")
    if user.disabled:
        raise JobRefusedError("The account this runs as is disabled.")
    return _user_principal(user)


async def admin_principal() -> Principal:
    """The admin, for work made before accounts existed."""
    if not await _login_enabled():
        return OPEN_PRINCIPAL
    from api import users

    for user in await users.list_users():
        if user.role == ROLE_ADMIN and not user.disabled:
            return _user_principal(user)
    return ENVIRONMENT_PRINCIPAL


async def job_principal(created_by: Optional[str]) -> Principal:
    """The caller of a job made by ``created_by`` (empty: before accounts)."""
    if not await _login_enabled():
        # No login: everyone is admin, and so is every job.
        return OPEN_PRINCIPAL
    if not created_by:
        return await admin_principal()
    return await principal_for_user(str(created_by))


@asynccontextmanager
async def run_as(
    created_by: Optional[str],
    *,
    notebook_id: Optional[str] = None,
    needed: str = permissions.NB_EDITOR,
    principal: Optional[Principal] = None,
) -> AsyncIterator[Principal]:
    """
    Run the block as the job's creator (or ``principal``, when already known).

    With ``notebook_id``, the caller must still have ``needed`` on it: a job
    whose maker lost access to the notebook is refused (``JobRefusedError``)
    rather than writing into it.
    """
    who = principal or await job_principal(created_by)
    with use_principal(who):
        if notebook_id:
            try:
                await permissions.require_notebook_role(who, notebook_id, needed)
            except PermissionDeniedError as e:
                raise JobRefusedError(str(e)) from e
            except NotFoundError as e:
                # The notebook is gone, or out of their reach.
                raise JobRefusedError(
                    "The account this runs as cannot open its notebook."
                ) from e
        yield who


async def creator_of(record_id: str) -> Optional[str]:
    """The ``created_by`` of a row (None when unset)."""
    rows = await repo_query(
        "SELECT VALUE created_by FROM $id", {"id": ensure_record_id(str(record_id))}
    )
    value = rows[0] if rows else None
    return str(value) if value else None


async def record_refusal(record_id: str, message: str) -> None:
    """Show a refused run on the job's row (``last_status`` / ``last_error``)."""
    logger.warning(f"{record_id} was not run: {message}")
    try:
        await repo_query(
            "UPDATE $id SET last_status = 'refused', last_error = $error, "
            "updated = time::now()",
            {"id": ensure_record_id(str(record_id)), "error": message[:300]},
        )
    except Exception as e:  # the row may have no such fields
        logger.debug(f"Could not record the refusal on {record_id}: {e}")


async def job_creator(target_id: str) -> Optional[str]:
    """
    Who a scheduled job acts for: the ``created_by`` of its row (feed,
    briefing, research schedule, connector sync), else of its schedule (a
    notebook's re-sync has no row of its own).
    """
    target = str(target_id)
    if not target.startswith("notebook:"):
        try:
            creator = await creator_of(target)
        except Exception:
            creator = None
        if creator:
            return creator
    rows = await repo_query(
        "SELECT VALUE created_by FROM schedule WHERE target = $target LIMIT 1",
        {"target": target},
    )
    value = rows[0] if rows else None
    return str(value) if value else None


async def _notebook_field(record_id: str) -> Optional[str]:
    try:
        rows = await repo_query(
            "SELECT VALUE notebook FROM $id", {"id": ensure_record_id(record_id)}
        )
    except Exception:
        return None
    return str(rows[0]) if rows and rows[0] else None


@asynccontextmanager
async def run_job(
    target_id: str, *, notebook_id: Optional[str] = None
) -> AsyncIterator[Principal]:
    """
    Run a scheduled job (or its "Run now") as its creator, checking they may
    still change its notebook. ``target_id`` is the job's row; for a
    notebook's re-sync it is the notebook itself.
    """
    target = str(target_id)
    notebook = notebook_id or (
        target if target.startswith("notebook:") else await _notebook_field(target)
    )
    async with run_as(await job_creator(target), notebook_id=notebook) as who:
        yield who


async def may_see_event(principal: Principal, data: Dict[str, Any]) -> bool:
    """
    Whether a webhook's creator may be told about an event: they can read a
    notebook it names, or the item it is about. Events about nothing in a
    notebook go to admins only.
    """
    try:
        notebooks = [str(n) for n in (data.get("notebook_ids") or []) if n]
        if data.get("notebook_id"):
            notebooks.append(str(data["notebook_id"]))
        if notebooks:
            roles = await permissions.notebook_roles(principal, notebooks)
            return any(roles.values())
        if data.get("source_id"):
            await permissions.require_source_role(principal, str(data["source_id"]))
        elif data.get("note_id"):
            await permissions.require_note_role(principal, str(data["note_id"]))
        elif data.get("episode_id"):
            await permissions.require_episode_role(principal, str(data["episode_id"]))
        elif data.get("artifact_id"):
            await permissions.require_artifact_role(principal, str(data["artifact_id"]))
        else:
            return principal.sees_all_notebooks
        return True
    except (NotFoundError, PermissionDeniedError):
        return False


async def webhook_may_receive(created_by: Optional[str], data: Dict[str, Any]) -> bool:
    """A webhook only hears about what its creator can read (ADR-045)."""
    try:
        who = await job_principal(created_by)
    except JobRefusedError:
        return False
    with use_principal(who):
        return await may_see_event(who, data)


@asynccontextmanager
async def webhook_job(delivery_id: str) -> AsyncIterator[bool]:
    """
    Deliver a queued webhook event as the webhook's creator. Yields False
    (and marks the delivery failed) when they may no longer read what the
    event is about, or their account is disabled or gone.
    """
    rows = await repo_query(
        "SELECT payload, webhook.created_by AS created_by FROM $id",
        {"id": ensure_record_id(str(delivery_id))},
    )
    if not rows:
        raise NotFoundError("Delivery not found")
    row = rows[0]
    created_by = row.get("created_by")
    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    try:
        who = await job_principal(str(created_by) if created_by else None)
    except JobRefusedError:
        who = None
    allowed = who is not None and await _may_see(who, payload or {})
    if who is None or not allowed:
        await repo_query(
            "UPDATE $id SET status = 'failed', attempts += [$attempt], "
            "updated = time::now()",
            {
                "id": ensure_record_id(str(delivery_id)),
                "attempt": {
                    "ok": False,
                    "error": "The webhook's creator can no longer read this.",
                },
            },
        )
        yield False
        return
    with use_principal(who):
        yield True


async def _may_see(who: Principal, payload: Dict[str, Any]) -> bool:
    with use_principal(who):
        return await may_see_event(who, payload)
