"""
Who may see, use, change and copy library items (ADR-044, migration 59).

Library items are the reusable things that are not in a notebook: custom
agents, transformations, Studio artifact types and podcast episode and
speaker profiles. Each has an owner (``created_by``, a user record id) and a
``visibility``:

- ``private``: only its owner sees and uses it (admins see it too).
- ``instance``: everyone signed in to the instance sees it, uses it and may
  copy it.

Only the owner changes or deletes an item. An item without an owner (made
before accounts, by the configured admin login, or built in) belongs to the
instance: admins change it. Admins may also unpublish or delete anyone's
item, to keep the shared library tidy, but not rewrite it.

A row that predates the visibility field reads as ``private`` when it has an
owner and ``instance`` when it has none, which is what it was before.
"""

from typing import Any, Dict, Iterable, List, Literal, Optional

from fastapi import Depends
from pydantic import BaseModel

from api.permissions import caller, get_principal
from api.principal import Principal
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)

PRIVATE = "private"
INSTANCE = "instance"
VISIBILITIES = (PRIVATE, INSTANCE)

# URL kind -> (table, what it is called in messages)
KINDS: Dict[str, tuple[str, str]] = {
    "agents": ("agent", "Agent"),
    "transformations": ("transformation", "Transformation"),
    "artifact-types": ("artifact_type", "Artifact type"),
    "episode-profiles": ("episode_profile", "Episode profile"),
    "speaker-profiles": ("speaker_profile", "Speaker profile"),
}
TABLES = {table: what for table, what in KINDS.values()}


class LibrarySharing(BaseModel):
    """How an item is shared, as the caller sees it."""

    visibility: Literal["private", "instance"] = "instance"
    owner_id: Optional[str] = None
    owner_name: Optional[str] = None
    is_mine: bool = False
    can_edit: bool = False
    can_publish: bool = False
    copied_from: Optional[str] = None


def visibility_of(row: Dict[str, Any]) -> str:
    value = row.get("visibility")
    if value in VISIBILITIES:
        return str(value)
    return PRIVATE if row.get("created_by") else INSTANCE


def owner_of(row: Dict[str, Any]) -> Optional[str]:
    value = row.get("created_by")
    return str(value) if value else None


def default_visibility(principal: Principal) -> str:
    """New items are private to their owner. Without accounts there is no
    one to keep them from, so they stay the instance's as before."""
    principal = caller(principal)
    return PRIVATE if principal.user_id else INSTANCE


def can_read(principal: Principal, row: Dict[str, Any]) -> bool:
    principal = caller(principal)
    if visibility_of(row) == INSTANCE or principal.sees_all_notebooks:
        return True
    owner = owner_of(row)
    return bool(owner and principal.user_id and owner == principal.user_id)


def can_edit(principal: Principal, row: Dict[str, Any]) -> bool:
    """The owner changes an item; admins change items nobody owns."""
    principal = caller(principal)
    if not principal.can_write:
        return False
    owner = owner_of(row)
    if owner and principal.user_id and owner == principal.user_id:
        return True
    if principal.is_admin and (owner is None or principal.user_id is None):
        return True
    return False


def can_publish(principal: Principal, row: Dict[str, Any]) -> bool:
    """Who may change the visibility: whoever edits it, and admins (moderation)."""
    principal = caller(principal)
    return can_edit(principal, row) or (principal.is_admin and principal.can_write)


def can_delete(principal: Principal, row: Dict[str, Any]) -> bool:
    return can_publish(principal, row)


def require_can_create(principal: Principal) -> None:
    """Editors and admins make library items; viewers and read-only keys use them."""
    principal = caller(principal)
    if not principal.can_create_notebooks:
        raise PermissionDeniedError("Your account can only use shared items.")


async def creator(principal: Principal = Depends(get_principal)) -> Principal:
    """The caller, if they may make library items: checked before the body is
    read, so a viewer is refused (403) whatever they send."""
    require_can_create(principal)
    return principal


def _table_of(record_id: str, table: str) -> str:
    raw = str(record_id or "").strip()
    if not raw:
        raise NotFoundError(f"{TABLES.get(table, 'Item')} not found")
    if ":" not in raw:
        raw = f"{table}:{raw}"
    if raw.split(":", 1)[0] != table:
        raise NotFoundError(f"{TABLES.get(table, 'Item')} not found")
    return raw


async def load_row(table: str, record_id: str) -> Dict[str, Any]:
    rid = _table_of(record_id, table)
    try:
        rows = await repo_query(
            "SELECT id, created_by, visibility, copied_from FROM $id",
            {"id": ensure_record_id(rid)},
        )
    except Exception:
        rows = []
    if not rows or not isinstance(rows[0], dict):
        raise NotFoundError(f"{TABLES.get(table, 'Item')} not found")
    return rows[0]


async def require_read(
    principal: Principal, table: str, record_id: str
) -> Dict[str, Any]:
    """The item's sharing row, or 404 when the caller may not see it."""
    row = await load_row(table, record_id)
    if not can_read(principal, row):
        raise NotFoundError(f"{TABLES.get(table, 'Item')} not found")
    return row


def check_read(principal: Principal, table: str, row: Dict[str, Any]) -> None:
    """The same for a row already loaded (it must carry created_by/visibility)."""
    if not can_read(principal, row):
        raise NotFoundError(f"{TABLES.get(table, 'Item')} not found")


async def require_edit(
    principal: Principal, table: str, record_id: str
) -> Dict[str, Any]:
    row = await require_read(principal, table, record_id)
    if not can_edit(principal, row):
        what = TABLES.get(table, "item").lower()
        raise PermissionDeniedError(f"Only the owner of this {what} can change it.")
    return row


async def require_delete(
    principal: Principal, table: str, record_id: str
) -> Dict[str, Any]:
    row = await require_read(principal, table, record_id)
    if not can_delete(principal, row):
        what = TABLES.get(table, "item").lower()
        raise PermissionDeniedError(f"Only the owner of this {what} can delete it.")
    return row


async def mark_created(
    record_id: str,
    principal: Principal,
    visibility: Optional[str] = None,
    copied_from: Optional[str] = None,
) -> None:
    """Record who made a new item and who may see it."""
    principal = caller(principal)
    value = visibility or default_visibility(principal)
    if value not in VISIBILITIES:
        raise InvalidInputError("Visibility must be 'private' or 'instance'")
    if ":" not in str(record_id or ""):
        return  # nothing was saved (a test double): nothing to mark
    await repo_query(
        "UPDATE $id SET created_by = $owner, visibility = $visibility, "
        "copied_from = $copied_from RETURN NONE",
        {
            "id": ensure_record_id(record_id),
            "owner": principal.user_id,
            "visibility": value,
            "copied_from": copied_from,
        },
    )


async def set_visibility(record_id: str, visibility: str) -> None:
    if visibility not in VISIBILITIES:
        raise InvalidInputError("Visibility must be 'private' or 'instance'")
    await repo_query(
        "UPDATE $id SET visibility = $visibility RETURN NONE",
        {"id": ensure_record_id(record_id), "visibility": visibility},
    )


async def sharing_rows(table: str, ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """created_by / visibility / copied_from of several items of one table."""
    wanted = [i for i in dict.fromkeys(str(i) for i in ids) if i]
    if not wanted:
        return {}
    rows = await repo_query(
        "SELECT id, created_by, visibility, copied_from FROM $ids",
        {"ids": [ensure_record_id(i) for i in wanted]},
    )
    return {str(r["id"]): r for r in rows or [] if isinstance(r, dict)}


async def user_names(user_ids: Iterable[str]) -> Dict[str, str]:
    wanted = [u for u in dict.fromkeys(user_ids) if u and u.startswith("user:")]
    if not wanted:
        return {}
    try:
        rows = await repo_query(
            "SELECT id, username, display_name FROM $ids",
            {"ids": [ensure_record_id(u) for u in wanted]},
        )
    except Exception:
        return {}
    return {
        str(r["id"]): str(r.get("display_name") or r.get("username") or "")
        for r in rows or []
        if isinstance(r, dict)
    }


def sharing_for(
    principal: Principal, row: Dict[str, Any], names: Dict[str, str]
) -> LibrarySharing:
    principal = caller(principal)
    owner = owner_of(row)
    return LibrarySharing(
        visibility=visibility_of(row),
        owner_id=owner,
        owner_name=names.get(owner) if owner else None,
        is_mine=bool(owner and principal.user_id and owner == principal.user_id),
        can_edit=can_edit(principal, row),
        can_publish=can_publish(principal, row),
        copied_from=str(row["copied_from"]) if row.get("copied_from") else None,
    )


async def visible_with_sharing(
    principal: Principal, table: str, ids: List[str]
) -> Dict[str, LibrarySharing]:
    """For a list: the sharing of each item the caller may see (others left out)."""
    rows = await sharing_rows(table, ids)
    names = await user_names(owner_of(r) or "" for r in rows.values())
    result: Dict[str, LibrarySharing] = {}
    for item_id in ids:
        row = rows.get(str(item_id))
        if row is None or not can_read(principal, row):
            continue
        result[str(item_id)] = sharing_for(principal, row, names)
    return result


async def one_sharing(principal: Principal, table: str, item_id: str) -> LibrarySharing:
    row = await require_read(principal, table, item_id)
    names = await user_names([owner_of(row) or ""])
    return sharing_for(principal, row, names)


async def usable_ids(
    table: str, ids: Iterable[str], user_id: Optional[str]
) -> List[str]:
    """Of ``ids``, those a job acting for ``user_id`` may use (no user: all)."""
    wanted = [str(i) for i in ids if i]
    if user_id is None or not wanted:
        return wanted
    rows = await sharing_rows(table, wanted)
    keep = []
    for item_id in wanted:
        row = rows.get(item_id)
        if row is None:
            continue
        if visibility_of(row) == INSTANCE or owner_of(row) == user_id:
            keep.append(item_id)
    return keep
