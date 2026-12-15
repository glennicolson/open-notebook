"""
Who may do what with a notebook (ADR-029). THE helper every router uses.

Roles on a notebook, from least to most: ``viewer`` (read), ``editor``
(change its sources, notes, chats, Studio items, feeds...), ``owner``
(also delete it, share it, give it away).

- An admin is owner of every notebook.
- The user in a notebook's ``owner`` field is its owner. A notebook without
  an owner belongs to the instance: only admins reach it.
- A ``notebook_share`` row gives a named user ``viewer`` or ``editor``.
- A featured notebook (ADR-044) gives every signed-in user ``viewer``. It
  is not added to ``accessible_notebook_ids``: featured notebooks are opened
  from the Gallery, not mixed into everyone's own lists and searches.
- An access key never gets more than ``viewer`` without the write scope, and
  reaches only its notebooks when it is limited to some.

A notebook the caller cannot see at all answers 404, as if it did not
exist; one they can see but not change answers 403.

Using it in a router::

    from api.permissions import get_principal, require_notebook_role

    @router.put("/notebooks/{notebook_id}/thing")
    async def change_thing(notebook_id: str, principal: Principal = Depends(get_principal)):
        await require_notebook_role(principal, notebook_id, "editor")

or as a dependency on a path parameter: ``Depends(notebook_access("editor"))``.
Anything that hangs off a notebook resolves to it first: ``require_source_role``,
``require_note_role``, ``require_chat_session``, ``require_artifact_role``,
``require_episode_role``, ``notebook_of_*``. Lists across notebooks filter
with ``accessible_notebook_ids`` / ``scope_notebook_ids``.
"""

from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from fastapi import Depends, Request

from api.principal import (
    KIND_ACCESS_KEY,
    KIND_ANONYMOUS,
    KIND_LINK,
    KIND_USER,
    OPEN_PRINCIPAL,
    Principal,
    current_principal,
    get_principal,
    require_admin,
    require_interactive,
    require_interactive_admin,
    require_writer,
)
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import NotFoundError, PermissionDeniedError

__all__ = [
    "acting_user_id",
    "record_id",
    "notebook_field_of",
    "caller",
    "require_can_create",
    "require_notebook_field_role",
    "require_notebooks_role",
    "NB_VIEWER",
    "NB_EDITOR",
    "NB_OWNER",
    "Principal",
    "get_principal",
    "require_admin",
    "require_interactive",
    "require_interactive_admin",
    "require_writer",
    "notebook_access",
    "notebook_role",
    "notebook_roles",
    "require_notebook_role",
    "accessible_notebook_ids",
    "scope_notebook_ids",
    "notebooks_of_source",
    "notebooks_of_note",
    "notebook_of_chat_session",
    "notebook_of_artifact",
    "notebook_of_episode",
    "require_source_role",
    "require_note_role",
    "require_chat_session",
    "require_artifact_role",
    "require_episode_role",
    "set_owner",
    "owner_value",
    "can_see_chat_session",
]

NB_VIEWER = "viewer"
NB_EDITOR = "editor"
NB_OWNER = "owner"
_RANK = {NB_VIEWER: 1, NB_EDITOR: 2, NB_OWNER: 3}


def _rank(role: Optional[str]) -> int:
    return _RANK.get(role or "", 0)


def _record_id(value: str, table: str) -> str:
    """``value`` as ``table:id`` text, refusing ids of another table."""
    raw = (value or "").strip()
    if not raw:
        raise NotFoundError(f"{table.capitalize()} not found")
    if ":" not in raw:
        raw = f"{table}:{raw}"
    prefix, _, key = raw.partition(":")
    if prefix != table:
        raise NotFoundError(f"{table.capitalize()} not found")
    # Text this function returned before (``notebook:⟨1⟩``) comes back the same.
    if len(key) >= 2 and key[0] == "⟨" and key[-1] == "⟩":
        raw = f"{table}:{key[1:-1].replace(chr(92) + '⟩', '⟩')}"
    try:
        return str(ensure_record_id(raw))
    except Exception:
        raise NotFoundError(f"{table.capitalize()} not found")


def caller(principal: Any) -> Principal:
    """
    The principal a check is about. FastAPI always injects a ``Principal``;
    a route function called directly from Python gets its ``Depends`` default
    instead. Inside a request (the built-in MCP server, agent tools) that is
    the request's caller (``current_principal``); outside one (tests, scripts,
    the worker) there is no caller to limit.
    """
    if isinstance(principal, Principal):
        return principal
    return current_principal() or OPEN_PRINCIPAL


def acting_user_id(principal: Any = None) -> Optional[str]:
    """The user record id to store in ``created_by`` (None: no user account,
    such as the configured admin login or no login at all)."""
    return caller(principal).user_id


def _link_like(principal: Principal) -> bool:
    """Share links, widget keys and anonymous requests: their notebooks only."""
    return principal.kind in (KIND_LINK, KIND_ANONYMOUS)


def _cap(principal: Principal, role: Optional[str]) -> Optional[str]:
    if role is None:
        return None
    if not principal.can_write:
        return NB_VIEWER
    return role


def _unrestricted(principal: Principal) -> bool:
    """An admin whose key (if any) is not narrowed: owner of everything, so
    checks need no lookup. A missing record still 404s in the route itself."""
    return principal.sees_all_notebooks and principal.notebook_ids is None


def _key_allows(principal: Principal, notebook_id: str) -> bool:
    return principal.notebook_ids is None or notebook_id in principal.notebook_ids


# --- roles on notebooks -------------------------------------------------------


async def notebook_roles(
    principal: Principal, notebook_ids: Iterable[str]
) -> Dict[str, Optional[str]]:
    """The caller's role on each notebook (None: no access). Keys are ``notebook:id``."""
    principal = caller(principal)
    ids = list(dict.fromkeys(_record_id(n, "notebook") for n in notebook_ids))
    result: Dict[str, Optional[str]] = {n: None for n in ids}
    wanted = [n for n in ids if _key_allows(principal, n)]
    if not wanted:
        return result
    if _link_like(principal):
        for n in wanted:
            result[n] = NB_VIEWER
        return result
    if principal.sees_all_notebooks:
        for n in wanted:
            result[n] = _cap(principal, NB_OWNER)
        return result
    if not principal.user_id:
        return result
    rows = await repo_query(
        "SELECT id, owner, featured, (SELECT VALUE role FROM notebook_share "
        "WHERE notebook = $parent.id AND user = $user)[0] AS shared "
        "FROM notebook WHERE id IN $ids",
        {
            "ids": [ensure_record_id(n) for n in wanted],
            "user": ensure_record_id(principal.user_id),
        },
    )
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        nb = str(row.get("id"))
        if row.get("owner") and str(row["owner"]) == principal.user_id:
            role: Optional[str] = NB_OWNER
        elif row.get("shared") in (NB_VIEWER, NB_EDITOR):
            role = str(row["shared"])
        elif row.get("featured") is True:
            # Featured for the whole instance (ADR-044): everyone signed in reads it.
            role = NB_VIEWER
        else:
            role = None
        result[nb] = _cap(principal, role)
    return result


async def notebook_role(principal: Principal, notebook_id: str) -> Optional[str]:
    """The caller's role on one notebook, or None."""
    principal = caller(principal)
    nb = _record_id(notebook_id, "notebook")
    return (await notebook_roles(principal, [notebook_id])).get(nb)


def _check(role: Optional[str], needed: str, what: str = "Notebook") -> str:
    if role is None:
        raise NotFoundError(f"{what} not found")
    if _rank(role) < _rank(needed):
        if role == NB_VIEWER:
            raise PermissionDeniedError(f"You can only read this {what.lower()}.")
        raise PermissionDeniedError(
            f"Only the owner of this {what.lower()} can do that."
        )
    return role


async def require_notebook_role(
    principal: Principal, notebook_id: str, needed: str = NB_VIEWER
) -> str:
    """
    Raise unless the caller has at least ``needed`` on the notebook: 404 when
    they cannot see it, 403 when they can but not enough. Returns the role.
    """
    return _check(await notebook_role(principal, notebook_id), needed)


async def require_notebooks_role(
    principal: Principal, notebook_ids: Sequence[str], needed: str = NB_VIEWER
) -> None:
    """The same for several notebooks at once."""
    roles = await notebook_roles(principal, notebook_ids)
    for role in roles.values():
        _check(role, needed)


def notebook_access(needed: str = NB_VIEWER, param: str = "notebook_id") -> Any:
    """
    A dependency for a route with the notebook id in its path::

        @router.get("/notebooks/{notebook_id}/x")
        async def x(notebook_id: str, principal: Principal = notebook_access("editor")):
    """

    async def dependency(request: Request) -> Principal:
        principal = await get_principal(request)
        await require_notebook_role(principal, request.path_params[param], needed)
        return principal

    return Depends(dependency)


async def accessible_notebook_ids(principal: Principal) -> Optional[Set[str]]:
    """
    Every notebook the caller can read, as ``notebook:id`` text, or None when
    that is all of them (an admin without a narrowed key).
    """
    principal = caller(principal)
    if _link_like(principal):
        return set(principal.notebook_ids or ())
    if principal.sees_all_notebooks:
        return (
            set(principal.notebook_ids) if principal.notebook_ids is not None else None
        )
    if not principal.user_id:
        return set()
    user = ensure_record_id(principal.user_id)
    owned = await repo_query(
        "SELECT VALUE id FROM notebook WHERE owner = $user", {"user": user}
    )
    shared = await repo_query(
        "SELECT VALUE notebook FROM notebook_share WHERE user = $user", {"user": user}
    )
    ids = {str(n) for n in (owned or []) + (shared or []) if n}
    if principal.notebook_ids is not None:
        ids &= set(principal.notebook_ids)
    return ids


async def scope_notebook_ids(
    principal: Principal, requested: Optional[Sequence[str]]
) -> Optional[List[str]]:
    """
    The notebooks a search, an ask or a library chat may look in.

    With notebooks requested, each must be readable (else 404) and they are
    returned. Without, None means "everything" (an unrestricted admin) and a
    list means only those, possibly none.
    """
    principal = caller(principal)
    if requested:
        ids = [_record_id(n, "notebook") for n in requested]
        await require_notebooks_role(principal, ids, NB_VIEWER)
        return ids
    allowed = await accessible_notebook_ids(principal)
    return None if allowed is None else sorted(allowed)


# --- what hangs off a notebook ----------------------------------------------------


async def notebooks_of_source(source_id: str) -> List[str]:
    rows = await repo_query(
        "SELECT VALUE out FROM reference WHERE in = $id",
        {"id": ensure_record_id(_record_id(source_id, "source"))},
    )
    return [str(r) for r in rows or [] if r]


async def notebooks_of_note(note_id: str) -> List[str]:
    rows = await repo_query(
        "SELECT VALUE out FROM artifact WHERE in = $id",
        {"id": ensure_record_id(_record_id(note_id, "note"))},
    )
    return [str(r) for r in rows or [] if r]


async def _owner_of(record_id: str) -> Optional[str]:
    rows = await repo_query(
        "SELECT VALUE owner FROM $id", {"id": ensure_record_id(record_id)}
    )
    if not rows:
        raise NotFoundError("Not found")
    return str(rows[0]) if rows[0] else None


async def _require_item_role(
    principal: Principal,
    record_id: str,
    notebooks: List[str],
    needed: str,
    what: str,
    all_notebooks: bool,
) -> str:
    """
    Role on a source or note: its own owner, or the best (``all_notebooks``:
    the weakest) role over the notebooks it is in.
    """
    principal = caller(principal)
    if principal.sees_all_notebooks and principal.notebook_ids is None:
        return _check(_cap(principal, NB_OWNER), needed, what)
    owner = await _owner_of(record_id)
    roles = await notebook_roles(principal, notebooks) if notebooks else {}
    values = list(roles.values())
    if all_notebooks and values:
        role = min(values, key=_rank) if all(values) else None
    else:
        role = max(values, key=_rank) if values else None
    if (
        owner
        and owner == principal.user_id
        and (principal.notebook_ids is None or role is not None)
    ):
        role = _cap(principal, NB_OWNER)
    return _check(role, needed, what)


async def require_source_role(
    principal: Principal,
    source_id: str,
    needed: str = NB_VIEWER,
    all_notebooks: bool = False,
) -> str:
    """
    Raise unless the caller may read (``viewer``) or change (``editor``) a
    source: they own it, or have the role on one of its notebooks. With
    ``all_notebooks`` (deleting it) the role is needed on every notebook it is in.
    """
    sid = _record_id(source_id, "source")
    if _unrestricted(caller(principal)):
        return _check(_cap(caller(principal), NB_OWNER), needed, "Source")
    return await _require_item_role(
        principal, sid, await notebooks_of_source(sid), needed, "Source", all_notebooks
    )


async def require_note_role(
    principal: Principal,
    note_id: str,
    needed: str = NB_VIEWER,
    all_notebooks: bool = False,
) -> str:
    nid = _record_id(note_id, "note")
    if _unrestricted(caller(principal)):
        return _check(_cap(caller(principal), NB_OWNER), needed, "Note")
    return await _require_item_role(
        principal, nid, await notebooks_of_note(nid), needed, "Note", all_notebooks
    )


async def notebook_of_chat_session(session_id: str) -> Dict[str, Any]:
    """
    A chat session's owner and what it is about: ``notebook`` / ``source``
    (from the refers_to edge) or the library ``scope``.
    """
    sid = _record_id(session_id, "chat_session")
    rows = await repo_query(
        "SELECT owner, scope, ->refers_to->notebook AS notebooks, "
        "->refers_to->source AS sources FROM $id",
        {"id": ensure_record_id(sid)},
    )
    row = rows[0] if rows and isinstance(rows[0], dict) else None
    if row is None:
        raise NotFoundError("Chat session not found")
    return {
        "owner": str(row["owner"]) if row.get("owner") else None,
        "notebooks": [str(n) for n in row.get("notebooks") or []],
        "sources": [str(s) for s in row.get("sources") or []],
        "scope": row.get("scope") if isinstance(row.get("scope"), dict) else None,
    }


def can_see_chat_session(principal: Principal, owner: Optional[str]) -> bool:
    """
    Chats are personal: a user sees their own; admins also see chats from
    before accounts existed (no owner). Without accounts, everyone sees all.
    """
    principal = caller(principal)
    if _link_like(principal):
        return False
    if principal.kind not in (KIND_USER, KIND_ACCESS_KEY) or not principal.user_id:
        return True
    if owner == principal.user_id:
        return True
    return owner is None and principal.sees_all_notebooks


async def require_chat_session(
    principal: Principal, session_id: str, needed: str = NB_VIEWER
) -> Dict[str, Any]:
    """
    Raise unless the caller may use this chat session: it is theirs and they
    may read what it is about. Returns ``notebook_of_chat_session``'s answer.
    Changing a chat (sending a message, renaming, deleting) is the owner's;
    reading the notebook is enough for that.
    """
    principal = caller(principal)
    info = await notebook_of_chat_session(session_id)
    if not can_see_chat_session(principal, info["owner"]):
        raise NotFoundError("Chat session not found")
    if needed != NB_VIEWER and not principal.can_write:
        raise PermissionDeniedError("This access key can only read.")
    if info["notebooks"]:
        await require_notebooks_role(principal, info["notebooks"], NB_VIEWER)
    for source in info["sources"]:
        await require_source_role(principal, source, NB_VIEWER)
    scope = info["scope"]
    if scope and scope.get("notebook_ids"):
        await require_notebooks_role(principal, scope["notebook_ids"], NB_VIEWER)
    return info


async def notebook_of_artifact(artifact_id: str) -> str:
    aid = _record_id(artifact_id, "generated_artifact")
    rows = await repo_query(
        "SELECT VALUE notebook FROM $id", {"id": ensure_record_id(aid)}
    )
    if not rows or not rows[0]:
        raise NotFoundError("Artifact not found")
    return str(rows[0])


async def require_artifact_role(
    principal: Principal, artifact_id: str, needed: str = NB_VIEWER
) -> str:
    """Raise unless the caller has ``needed`` on the Studio artifact's notebook."""
    principal = caller(principal)
    if _unrestricted(principal):
        _record_id(artifact_id, "generated_artifact")
        return _check(_cap(principal, NB_OWNER), needed, "Artifact")
    notebook = await notebook_of_artifact(artifact_id)
    return _check(await notebook_role(principal, notebook), needed, "Artifact")


async def notebook_of_episode(episode_id: str) -> Optional[str]:
    eid = _record_id(episode_id, "episode")
    rows = await repo_query(
        "SELECT VALUE notebook FROM $id", {"id": ensure_record_id(eid)}
    )
    if not rows:
        raise NotFoundError("Episode not found")
    return str(rows[0]) if rows[0] else None


async def require_episode_role(
    principal: Principal, episode_id: str, needed: str = NB_VIEWER
) -> None:
    """
    Raise unless the caller may reach a podcast episode: through its notebook,
    or, for an episode without one, only an admin.
    """
    principal = caller(principal)
    if _unrestricted(principal):
        _check(_cap(principal, NB_OWNER), needed, "Episode")
        return
    notebook = await notebook_of_episode(episode_id)
    if notebook is None:
        if not principal.sees_all_notebooks or principal.notebook_ids is not None:
            raise NotFoundError("Episode not found")
        _check(_cap(principal, NB_OWNER), needed, "Episode")
        return
    _check(await notebook_role(principal, notebook), needed, "Episode")


def record_id(value: str, table: str) -> str:
    """``value`` as ``table:id`` (a bare id gets the table), or 404 for an id
    of another table."""
    return _record_id(value, table)


async def notebook_field_of(rid: str, what: str = "Item") -> Optional[str]:
    """The ``notebook`` field of a row (None when it has none); 404 when missing."""
    rows = await repo_query(
        "SELECT VALUE notebook FROM $id", {"id": ensure_record_id(rid)}
    )
    if not rows:
        raise NotFoundError(f"{what} not found")
    return str(rows[0]) if rows[0] else None


async def require_notebook_field_role(
    principal: Principal, record_id: str, needed: str = NB_VIEWER, what: str = "Item"
) -> str:
    """For rows with a ``notebook`` field (watcher, briefing, discovery run,
    flashcard, quiz attempt): the caller's role on that notebook."""
    principal = caller(principal)
    rows = await repo_query(
        "SELECT VALUE notebook FROM $id", {"id": ensure_record_id(record_id)}
    )
    if not rows or not rows[0]:
        raise NotFoundError(f"{what} not found")
    return _check(await notebook_role(principal, str(rows[0])), needed, what)


# --- ownership ---------------------------------------------------------------------


def owner_value(principal: Principal) -> Any:
    """What to store in ``owner`` for something this caller creates."""
    principal = caller(principal)
    return ensure_record_id(principal.user_id) if principal.user_id else None


async def set_owner(record_id: str, principal: Principal) -> None:
    """Record the caller as the owner of a notebook, source, note or chat."""
    principal = caller(principal)
    if not principal.user_id:
        return
    await repo_query(
        "UPDATE $id SET owner = $owner RETURN NONE",
        {"id": ensure_record_id(record_id), "owner": owner_value(principal)},
    )


async def require_can_create(principal: Principal) -> None:
    """Editors and admins create notebooks and library items; viewers cannot."""
    principal = caller(principal)
    if not principal.can_create_notebooks:
        raise PermissionDeniedError(
            "Your account can only read notebooks shared with it."
        )


# --- library-wide searches ------------------------------------------------------------


async def _readable_for_current_caller() -> Optional[Set[str]]:
    """For open_notebook.access: the current request's readable notebooks."""
    principal = current_principal()
    if principal is None:
        return None  # not inside a request: the worker, a script, a test
    return await accessible_notebook_ids(principal)


def _register() -> None:
    from open_notebook.access import register_scope_resolver, register_user_resolver

    register_scope_resolver(_readable_for_current_caller)
    register_user_resolver(lambda: (current_principal() or OPEN_PRINCIPAL).user_id)


_register()
