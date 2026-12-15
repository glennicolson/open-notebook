"""
Sharing a notebook with people, and read-only links (ADR-029).

- GET    /notebooks/{id}/shares             owner, your role, who it is shared with
- PUT    /notebooks/{id}/shares             share with a user as viewer or editor (owner)
- DELETE /notebooks/{id}/shares/{user_id}   stop sharing (owner; or yourself, to leave)
- PUT    /notebooks/{id}/owner              give the notebook to someone else (owner)
- GET    /notebooks/{id}/share-links        the read-only links (editor)
- POST   /notebooks/{id}/share-links        make one; its token is in the answer, once
- DELETE /share-links/{link_id}             revoke one (editor of its notebook)

The public page a link opens is api/routers/shared.py. Access keys reach none
of this (api/auth.py): sharing is done by people in the app.
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request
from langchain_core.runnables import RunnableConfig

from api import audit, share_links, users
from api.auth_login import SOURCE_DATABASE, get_login_config
from api.models_accounts import (
    NotebookOwnerRequest,
    NotebookShareEntry,
    NotebookShareRequest,
    NotebookSharesResponse,
    ShareLinkCreatedResponse,
    ShareLinkCreateRequest,
    ShareLinkInfo,
    ShareLinkListResponse,
    UserDirectoryEntry,
)
from api.permissions import (
    NB_EDITOR,
    NB_OWNER,
    NB_VIEWER,
    _record_id,
    require_artifact_role,
    require_chat_session,
    require_notebook_role,
)
from api.principal import ROLE_ADMIN, Principal, require_interactive
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import ConflictError, InvalidInputError, NotFoundError

router = APIRouter(tags=["sharing"])


async def _accounts() -> None:
    config = await get_login_config()
    if config.source != SOURCE_DATABASE:
        raise ConflictError(
            "Sharing with people needs accounts. Create the first account first."
        )


def _entry(user: users.User) -> UserDirectoryEntry:
    return UserDirectoryEntry(
        id=user.id, username=user.username, display_name=user.name
    )


@router.get("/notebooks/{notebook_id}/shares", response_model=NotebookSharesResponse)
async def list_shares(
    notebook_id: str, principal: Principal = Depends(require_interactive)
):
    nb = _record_id(notebook_id, "notebook")
    role = await require_notebook_role(principal, nb, NB_VIEWER)
    rows = await repo_query("SELECT owner FROM $nb", {"nb": ensure_record_id(nb)})
    owner_id = str(rows[0]["owner"]) if rows and rows[0].get("owner") else None
    owner = await users.get_user(owner_id) if owner_id else None
    shares = await repo_query(
        "SELECT user, role, created FROM notebook_share WHERE notebook = $nb "
        "ORDER BY created ASC",
        {"nb": ensure_record_id(nb)},
    )
    entries = []
    for share in shares or []:
        user = await users.get_user(str(share.get("user")))
        if user is None:
            continue
        entries.append(
            NotebookShareEntry(
                user_id=user.id,
                username=user.username,
                display_name=user.name,
                role=share.get("role") or NB_VIEWER,
                created=share.get("created"),
            )
        )
    return NotebookSharesResponse(
        owner=_entry(owner) if owner else None,
        your_role=role,  # type: ignore[arg-type]
        shares=entries,
    )


@router.put("/notebooks/{notebook_id}/shares", response_model=NotebookSharesResponse)
async def share_notebook(
    notebook_id: str,
    payload: NotebookShareRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """Share with a user as viewer or editor, or change their role."""
    await _accounts()
    nb = _record_id(notebook_id, "notebook")
    await require_notebook_role(principal, nb, NB_OWNER)
    user = await users.require_user(payload.user_id)
    if user.disabled:
        raise InvalidInputError("That account is disabled.")
    rows = await repo_query("SELECT owner FROM $nb", {"nb": ensure_record_id(nb)})
    if rows and rows[0].get("owner") and str(rows[0]["owner"]) == user.id:
        raise InvalidInputError("That user owns this notebook.")
    if user.role == ROLE_ADMIN:
        raise InvalidInputError("Admins can open every notebook already.")
    await repo_query(
        "UPSERT notebook_share SET role = $role, created_by = $by "
        "WHERE notebook = $nb AND user = $user RETURN NONE",
        {
            "nb": ensure_record_id(nb),
            "user": ensure_record_id(user.id),
            "role": payload.role,
            "by": ensure_record_id(principal.user_id) if principal.user_id else None,
        },
    )
    existing = await repo_query(
        "SELECT id FROM notebook_share WHERE notebook = $nb AND user = $user",
        {"nb": ensure_record_id(nb), "user": ensure_record_id(user.id)},
    )
    if not existing:
        await repo_query(
            "CREATE notebook_share SET notebook = $nb, user = $user, role = $role, "
            "created_by = $by RETURN NONE",
            {
                "nb": ensure_record_id(nb),
                "user": ensure_record_id(user.id),
                "role": payload.role,
                "by": ensure_record_id(principal.user_id)
                if principal.user_id
                else None,
            },
        )
    await audit.record(
        "notebook.shared",
        request=request,
        principal=principal,
        target=nb,
        detail={"user": user.username, "role": payload.role},
    )
    return await list_shares(nb, principal)


@router.delete(
    "/notebooks/{notebook_id}/shares/{user_id}", response_model=NotebookSharesResponse
)
async def unshare_notebook(
    notebook_id: str,
    user_id: str,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """Stop sharing with a user. Anyone may take themselves off a notebook."""
    nb = _record_id(notebook_id, "notebook")
    target = _record_id(user_id, "user")
    if target != principal.user_id:
        await require_notebook_role(principal, nb, NB_OWNER)
    rows = await repo_query(
        "DELETE notebook_share WHERE notebook = $nb AND user = $user RETURN BEFORE",
        {"nb": ensure_record_id(nb), "user": ensure_record_id(target)},
    )
    if not rows:
        raise NotFoundError("This notebook is not shared with that user")
    await audit.record(
        "notebook.unshared",
        request=request,
        principal=principal,
        target=nb,
        detail={"user": target},
    )
    if target == principal.user_id and not principal.sees_all_notebooks:
        return NotebookSharesResponse(owner=None, your_role=NB_VIEWER, shares=[])
    return await list_shares(nb, principal)


@router.put("/notebooks/{notebook_id}/owner", response_model=NotebookSharesResponse)
async def transfer_notebook(
    notebook_id: str,
    payload: NotebookOwnerRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """
    Give the notebook to another user. The previous owner keeps editing it
    (an editor share) unless they are an admin.
    """
    await _accounts()
    nb = _record_id(notebook_id, "notebook")
    await require_notebook_role(principal, nb, NB_OWNER)
    user = await users.require_user(payload.user_id)
    if user.disabled or user.role == "viewer":
        raise InvalidInputError("Give the notebook to an enabled editor or admin.")
    rows = await repo_query("SELECT owner FROM $nb", {"nb": ensure_record_id(nb)})
    previous = str(rows[0]["owner"]) if rows and rows[0].get("owner") else None
    await repo_query(
        "UPDATE $nb SET owner = $owner RETURN NONE",
        {"nb": ensure_record_id(nb), "owner": ensure_record_id(user.id)},
    )
    await repo_query(
        "DELETE notebook_share WHERE notebook = $nb AND user = $user RETURN NONE",
        {"nb": ensure_record_id(nb), "user": ensure_record_id(user.id)},
    )
    if previous and previous != user.id:
        old = await users.get_user(previous)
        if old is not None and old.role != ROLE_ADMIN:
            await repo_query(
                "CREATE notebook_share SET notebook = $nb, user = $user, "
                "role = 'editor', created_by = $user RETURN NONE",
                {"nb": ensure_record_id(nb), "user": ensure_record_id(previous)},
            )
    await audit.record(
        "notebook.owner_changed",
        request=request,
        principal=principal,
        target=nb,
        detail={"from": previous, "to": user.id},
    )
    return await list_shares(nb, principal)


# --- read-only links -------------------------------------------------------------------


@router.get(
    "/notebooks/{notebook_id}/share-links", response_model=ShareLinkListResponse
)
async def list_share_links(
    notebook_id: str, principal: Principal = Depends(require_interactive)
):
    nb = _record_id(notebook_id, "notebook")
    await require_notebook_role(principal, nb, NB_EDITOR)
    return ShareLinkListResponse(links=await share_links.list_links(nb))


async def _chat_snapshot(session_id: str) -> Dict[str, Any]:
    from api.routers._chat_shared import extract_chat_messages
    from open_notebook.graphs.chat import graph as chat_graph

    sid = _record_id(session_id, "chat_session")
    rows = await repo_query("SELECT title FROM $id", {"id": ensure_record_id(sid)})
    title: Optional[str] = rows[0].get("title") if rows else None
    state = await chat_graph.aget_state(
        config=RunnableConfig(configurable={"thread_id": sid})
    )
    raw = state.values.get("messages", []) if state and state.values else []
    messages = [
        {"role": m.type, "content": m.content}
        for m in extract_chat_messages(raw)
        if m.type in ("human", "ai")
    ]
    return {"title": title, "messages": messages}


@router.post(
    "/notebooks/{notebook_id}/share-links", response_model=ShareLinkCreatedResponse
)
async def create_share_link(
    notebook_id: str,
    payload: ShareLinkCreateRequest,
    request: Request,
    principal: Principal = Depends(require_interactive),
):
    """
    A read-only link anyone who has it can open without signing in: the
    notebook (notes, source list, Studio artifacts), one artifact, or a
    snapshot of one chat as it is now.
    """
    nb = _record_id(notebook_id, "notebook")
    await require_notebook_role(principal, nb, NB_EDITOR)
    target: Optional[str] = None
    snapshot: Optional[Dict[str, Any]] = None
    if payload.kind == "artifact":
        if not payload.target_id:
            raise InvalidInputError("Choose the artifact to share.")
        target = _record_id(payload.target_id, "generated_artifact")
        await require_artifact_role(principal, target, NB_VIEWER)
        rows = await repo_query(
            "SELECT VALUE notebook FROM $id", {"id": ensure_record_id(target)}
        )
        if not rows or str(rows[0]) != nb:
            raise NotFoundError("Artifact not found in this notebook")
    elif payload.kind == "chat":
        if not payload.target_id:
            raise InvalidInputError("Choose the chat to share.")
        target = _record_id(payload.target_id, "chat_session")
        info = await require_chat_session(principal, target, NB_VIEWER)
        if nb not in info["notebooks"]:
            raise NotFoundError("Chat not found in this notebook")
        snapshot = await _chat_snapshot(target)
    link, token = await share_links.create_link(
        nb,
        payload.kind,
        target,
        payload.label,
        payload.expires_in_days,
        principal.user_id,
        snapshot,
    )
    await audit.record(
        "share_link.created",
        request=request,
        principal=principal,
        target=nb,
        detail={"kind": payload.kind, "link": link.id[:12], "item": target},
    )
    return ShareLinkCreatedResponse(link=link, token=token, url_path=f"/shared/{token}")


@router.delete("/share-links/{link_id}", response_model=ShareLinkInfo)
async def revoke_share_link(
    link_id: str, request: Request, principal: Principal = Depends(require_interactive)
):
    link = await share_links.get_link(link_id)
    if link is None:
        raise NotFoundError("Share link not found")
    await require_notebook_role(principal, link.notebook_id, NB_EDITOR)
    await share_links.revoke_link(link.id)
    await audit.record(
        "share_link.revoked",
        request=request,
        principal=principal,
        target=link.notebook_id,
        detail={"kind": link.kind, "link": link.id[:12]},
    )
    return link
