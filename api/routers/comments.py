"""
Comments on notes, sources (a quoted passage), Studio artifacts and chat
answers, with threads, @mentions, resolve and reopen.

- GET    /notebooks/{id}/comments          threads (filter by target), viewer
- GET    /notebooks/{id}/comments/counts   open/total threads per item, viewer
- GET    /notebooks/{id}/mentionable       people who can see the notebook
- POST   /notebooks/{id}/comments          start a thread (viewer and up)
- POST   /comments/{id}/replies            reply to a thread
- PATCH  /comments/{id}                    edit your own comment
- DELETE /comments/{id}                    delete your own (owner/admin: any)
- POST   /comments/{id}/resolve | /reopen  resolve or reopen a thread

Anyone who can read the notebook may comment (viewers too, as in Gemini's
Viewer role), but not a read-only access key or a share link. Comments on a
chat answer are seen only by people who may see that chat session.
Mentions are limited to people who can see what is commented on; mentions
and replies notify people (api/routers/notifications.py).
"""

from typing import Any, Dict, List, Literal, Optional, Set

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api import users
from api.permissions import (
    NB_OWNER,
    NB_VIEWER,
    Principal,
    can_see_chat_session,
    get_principal,
    notebook_of_artifact,
    notebook_of_chat_session,
    notebooks_of_note,
    notebooks_of_source,
    record_id,
    require_chat_session,
    require_notebook_role,
)
from api.principal import KIND_ANONYMOUS, KIND_LINK, KIND_USER
from open_notebook.collab import comments as store
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)

router = APIRouter(tags=["comments"])

TargetKind = Literal["note", "source", "artifact", "chat_message"]


# --- models ---------------------------------------------------------------------------


class CommentAnchor(BaseModel):
    """The passage of a source a comment is about."""

    quote: str = Field(..., min_length=1, max_length=2000)
    prefix: str = Field("", max_length=300)
    suffix: str = Field("", max_length=300)
    start: Optional[int] = Field(None, ge=0)
    end: Optional[int] = Field(None, ge=0)


class CommentCreateRequest(BaseModel):
    target_kind: TargetKind
    target_id: str = Field(..., min_length=1, max_length=400)
    body: str = Field(..., min_length=1, max_length=store.MAX_BODY)
    anchor: Optional[CommentAnchor] = None
    mentions: List[str] = Field(default_factory=list, max_length=store.MAX_MENTIONS)


class CommentReplyRequest(BaseModel):
    body: str = Field(..., min_length=1, max_length=store.MAX_BODY)
    mentions: List[str] = Field(default_factory=list, max_length=store.MAX_MENTIONS)


class CommentUpdateRequest(BaseModel):
    body: str = Field(..., min_length=1, max_length=store.MAX_BODY)
    mentions: Optional[List[str]] = Field(None, max_length=store.MAX_MENTIONS)


class CommentPerson(BaseModel):
    id: str
    username: str
    display_name: str


class CommentResponse(BaseModel):
    id: str
    notebook_id: str
    target_kind: str
    target_id: str
    anchor: Optional[Dict[str, Any]] = None
    parent_id: Optional[str] = None
    body: str
    mentions: List[CommentPerson] = Field(default_factory=list)
    author_id: Optional[str] = None
    author_name: str = ""
    is_mine: bool = False
    resolved: bool = False
    resolved_by: Optional[str] = None
    resolved_at: Optional[str] = None
    edited_at: Optional[str] = None
    created: Optional[str] = None
    updated: Optional[str] = None
    can_edit: bool = False
    can_delete: bool = False


class CommentThreadResponse(CommentResponse):
    replies: List[CommentResponse] = Field(default_factory=list)


class CommentThreadListResponse(BaseModel):
    threads: List[CommentThreadResponse]
    can_comment: bool


class CommentCount(BaseModel):
    target_kind: str
    target_id: str
    open: int
    total: int


class CommentCountsResponse(BaseModel):
    counts: List[CommentCount]


class MentionableResponse(BaseModel):
    people: List[CommentPerson]


class CommentDeletedResponse(BaseModel):
    deleted: bool = True


# --- who may do what ------------------------------------------------------------------


def _may_write(principal: Principal) -> bool:
    return principal.kind not in (KIND_LINK, KIND_ANONYMOUS) and principal.can_write


def _require_may_write(principal: Principal) -> None:
    if not _may_write(principal):
        raise PermissionDeniedError("Comments need a signed-in account that can write.")


def _is_mine(principal: Principal, comment: Dict[str, Any]) -> bool:
    # Without accounts (no user id) everyone is the same admin.
    return comment.get("created_by") == principal.user_id


def _author_name(principal: Principal) -> str:
    if principal.kind == KIND_USER or principal.user_id:
        return principal.display_name or principal.username or ""
    return ""


async def _target_notebooks(kind: str, target_id: str) -> List[str]:
    """The notebooks an item is in (a 404 for an id of the wrong kind)."""
    if kind == "note":
        return await notebooks_of_note(record_id(target_id, "note"))
    if kind == "source":
        return await notebooks_of_source(record_id(target_id, "source"))
    if kind == "artifact":
        return [await notebook_of_artifact(record_id(target_id, "generated_artifact"))]
    session_id, _ = store.split_chat_target(target_id)
    info = await notebook_of_chat_session(session_id)
    notebooks = list(info["notebooks"])
    for source in info["sources"]:
        notebooks.extend(await notebooks_of_source(source))
    return notebooks


def _normalize_target(kind: str, target_id: str) -> str:
    if kind == "note":
        return record_id(target_id, "note")
    if kind == "source":
        return record_id(target_id, "source")
    if kind == "artifact":
        return record_id(target_id, "generated_artifact")
    session, message = store.split_chat_target(target_id)
    return f"{record_id(session, 'chat_session')}#{message}"


async def _check_target(
    principal: Principal, notebook_id: str, kind: str, target_id: str
) -> str:
    """The target, normalized, after checking it is in the notebook (and, for
    a chat answer, that the caller may see that chat)."""
    target = _normalize_target(kind, target_id)
    if notebook_id not in await _target_notebooks(kind, target):
        raise NotFoundError("Nothing to comment on here")
    if kind == "chat_message":
        await require_chat_session(principal, store.split_chat_target(target)[0])
    return target


async def _chat_owner(target_id: str) -> Optional[str]:
    session, _ = store.split_chat_target(target_id)
    return (await notebook_of_chat_session(session))["owner"]


async def _visible(
    principal: Principal, comments: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Drop comments on chat answers the caller may not see."""
    seen: Dict[str, bool] = {}
    kept = []
    for c in comments:
        if c["target_kind"] == "chat_message":
            session = c["target_id"].partition("#")[0]
            if session not in seen:
                try:
                    await require_chat_session(principal, session)
                    seen[session] = True
                except (NotFoundError, PermissionDeniedError):
                    seen[session] = False
            if not seen[session]:
                continue
        kept.append(c)
    return kept


async def notebook_members(notebook_id: str) -> Dict[str, users.User]:
    """Enabled accounts that can read the notebook: owner, shares, admins."""
    nb = ensure_record_id(notebook_id)
    ids: Set[str] = set()
    for query in (
        "SELECT VALUE owner FROM $nb",
        "SELECT VALUE user FROM notebook_share WHERE notebook = $nb",
        "SELECT VALUE id FROM user WHERE role = 'admin'",
    ):
        ids.update(str(v) for v in await repo_query(query, {"nb": nb}) or [] if v)
    members: Dict[str, users.User] = {}
    for uid in sorted(ids):
        user = await users.get_user_cached(uid)
        if user is not None and not user.disabled:
            members[user.id] = user
    return members


async def _may_see(
    user: users.User, kind: str, target_id: str, members: Dict[str, users.User]
) -> bool:
    if user.id not in members:
        return False
    if kind != "chat_message":
        return True
    principal = Principal(
        kind=KIND_USER, role=user.role, user_id=user.id, username=user.username
    )
    return can_see_chat_session(principal, await _chat_owner(target_id))


async def _check_mentions(
    notebook_id: str, kind: str, target_id: str, mentions: List[str]
) -> List[str]:
    wanted = [str(m).strip() for m in mentions if str(m).strip()]
    if not wanted:
        return []
    members = await notebook_members(notebook_id)
    kept: List[str] = []
    for raw in dict.fromkeys(wanted):
        uid = raw if raw.startswith("user:") else f"user:{raw}"
        user = members.get(uid)
        if user is None or not await _may_see(user, kind, target_id, members):
            raise InvalidInputError(
                "You can only mention people who can see what you comment on."
            )
        kept.append(user.id)
    return kept


async def _people(ids: List[str]) -> List[CommentPerson]:
    out = []
    for uid in ids:
        user = await users.get_user_cached(uid)
        if user is not None:
            out.append(
                CommentPerson(
                    id=user.id, username=user.username, display_name=user.name
                )
            )
    return out


async def _response(
    principal: Principal, comment: Dict[str, Any], role: Optional[str]
) -> CommentResponse:
    mine = _is_mine(principal, comment)
    writer = _may_write(principal)
    return CommentResponse(
        id=comment["id"],
        notebook_id=comment["notebook_id"],
        target_kind=comment["target_kind"],
        target_id=comment["target_id"],
        anchor=comment.get("anchor"),
        parent_id=comment.get("parent_id"),
        body=comment["body"],
        mentions=await _people(comment.get("mentions") or []),
        author_id=comment.get("created_by"),
        author_name=comment.get("author_name") or "",
        is_mine=mine,
        resolved=comment.get("resolved", False),
        resolved_by=comment.get("resolved_by"),
        resolved_at=comment.get("resolved_at"),
        edited_at=comment.get("edited_at"),
        created=comment.get("created"),
        updated=comment.get("updated"),
        can_edit=writer and mine,
        can_delete=writer and (mine or role == NB_OWNER),
    )


async def _thread_response(
    principal: Principal, thread: Dict[str, Any], role: Optional[str]
) -> CommentThreadResponse:
    root = await _response(principal, thread, role)
    replies = [await _response(principal, r, role) for r in thread["replies"]]
    return CommentThreadResponse(**root.model_dump(), replies=replies)


async def _load(principal: Principal, comment_id: str) -> tuple[Dict[str, Any], str]:
    """A comment the caller may read, with their role on its notebook."""
    comment = await store.get_comment(comment_id)
    role = await require_notebook_role(principal, comment["notebook_id"], NB_VIEWER)
    if comment["target_kind"] == "chat_message":
        await require_chat_session(
            principal, store.split_chat_target(comment["target_id"])[0]
        )
    return comment, role


async def _notify(
    principal: Principal,
    comment: Dict[str, Any],
    mentioned: List[str],
    thread_root: Optional[str],
) -> None:
    recipients: Dict[str, str] = {}
    if thread_root:
        members = await notebook_members(comment["notebook_id"])
        for uid in await store.thread_participants(thread_root):
            user = members.get(uid)
            if user is not None and await _may_see(
                user, comment["target_kind"], comment["target_id"], members
            ):
                recipients[uid] = "reply"
    for uid in mentioned:
        recipients[uid] = "mention"
    recipients.pop(principal.user_id or "", None)
    await store.notify(recipients, comment, principal.user_id, _author_name(principal))


# --- routes -------------------------------------------------------------------------------


@router.get(
    "/notebooks/{notebook_id}/comments", response_model=CommentThreadListResponse
)
async def list_comments(
    notebook_id: str,
    target_kind: Optional[TargetKind] = Query(None),
    target_id: Optional[str] = Query(None, max_length=400),
    principal: Principal = Depends(get_principal),
):
    """Threads of a notebook, or of one item in it, newest first."""
    nb = record_id(notebook_id, "notebook")
    role = await require_notebook_role(principal, nb, NB_VIEWER)
    target = None
    if target_kind and target_id:
        target = await _check_target(principal, nb, target_kind, target_id)
    comments = await store.list_comments(nb, target_kind, target)
    threads = store.group_threads(await _visible(principal, comments))
    return CommentThreadListResponse(
        threads=[await _thread_response(principal, t, role) for t in threads],
        can_comment=_may_write(principal),
    )


@router.get(
    "/notebooks/{notebook_id}/comments/counts", response_model=CommentCountsResponse
)
async def comment_counts(
    notebook_id: str, principal: Principal = Depends(get_principal)
):
    """How many threads each item has (chat answers: only the caller's chats)."""
    nb = record_id(notebook_id, "notebook")
    await require_notebook_role(principal, nb, NB_VIEWER)
    counts = []
    for row in await store.counts_by_target(nb):
        if row["target_kind"] == "chat_message":
            probe = {"target_kind": "chat_message", "target_id": row["target_id"]}
            if not await _visible(principal, [probe]):
                continue
        counts.append(CommentCount(**row))
    return CommentCountsResponse(counts=counts)


@router.get("/notebooks/{notebook_id}/mentionable", response_model=MentionableResponse)
async def mentionable(
    notebook_id: str,
    q: Optional[str] = Query(None, max_length=100),
    principal: Principal = Depends(get_principal),
):
    """People who can see the notebook, for @mention suggestions."""
    nb = record_id(notebook_id, "notebook")
    await require_notebook_role(principal, nb, NB_VIEWER)
    needle = (q or "").strip().lower().lstrip("@")
    people = [
        CommentPerson(id=u.id, username=u.username, display_name=u.name)
        for u in (await notebook_members(nb)).values()
        if not needle
        or needle in u.username.lower()
        or needle in (u.display_name or "").lower()
    ]
    people.sort(key=lambda p: p.display_name.lower())
    return MentionableResponse(people=people[:50])


@router.post("/notebooks/{notebook_id}/comments", response_model=CommentThreadResponse)
async def create_comment(
    notebook_id: str,
    request: CommentCreateRequest,
    principal: Principal = Depends(get_principal),
):
    """Start a thread on a note, a source passage, an artifact or a chat answer."""
    nb = record_id(notebook_id, "notebook")
    role = await require_notebook_role(principal, nb, NB_VIEWER)
    _require_may_write(principal)
    target = await _check_target(principal, nb, request.target_kind, request.target_id)
    mentioned = await _check_mentions(nb, request.target_kind, target, request.mentions)
    comment = await store.create_comment(
        notebook_id=nb,
        target_kind=request.target_kind,
        target_id=target,
        body=request.body,
        created_by=principal.user_id,
        author_name=_author_name(principal),
        anchor=request.anchor.model_dump() if request.anchor else None,
        mentions=mentioned,
    )
    await _notify(principal, comment, mentioned, None)
    return await _thread_response(principal, {**comment, "replies": []}, role)


@router.post("/comments/{comment_id}/replies", response_model=CommentResponse)
async def reply(
    comment_id: str,
    request: CommentReplyRequest,
    principal: Principal = Depends(get_principal),
):
    """Reply to a thread (replying to a reply joins its thread)."""
    comment, role = await _load(principal, comment_id)
    _require_may_write(principal)
    root_id = comment["parent_id"] or comment["id"]
    mentioned = await _check_mentions(
        comment["notebook_id"],
        comment["target_kind"],
        comment["target_id"],
        request.mentions,
    )
    created = await store.create_comment(
        notebook_id=comment["notebook_id"],
        target_kind=comment["target_kind"],
        target_id=comment["target_id"],
        body=request.body,
        created_by=principal.user_id,
        author_name=_author_name(principal),
        parent_id=root_id,
        mentions=mentioned,
    )
    await _notify(principal, created, mentioned, root_id)
    return await _response(principal, created, role)


@router.patch("/comments/{comment_id}", response_model=CommentResponse)
async def edit_comment(
    comment_id: str,
    request: CommentUpdateRequest,
    principal: Principal = Depends(get_principal),
):
    """Change the text of your own comment."""
    comment, role = await _load(principal, comment_id)
    _require_may_write(principal)
    if not _is_mine(principal, comment):
        raise PermissionDeniedError("You can only edit your own comments.")
    mentioned = None
    if request.mentions is not None:
        mentioned = await _check_mentions(
            comment["notebook_id"],
            comment["target_kind"],
            comment["target_id"],
            request.mentions,
        )
    updated = await store.update_comment(comment["id"], request.body, mentioned)
    added = [m for m in mentioned or [] if m not in comment.get("mentions", [])]
    if added:
        await _notify(principal, updated, added, None)
    return await _response(principal, updated, role)


@router.delete("/comments/{comment_id}", response_model=CommentDeletedResponse)
async def delete_comment(
    comment_id: str, principal: Principal = Depends(get_principal)
):
    """Delete your own comment; the notebook's owner may delete any. Deleting
    the first comment of a thread deletes the thread."""
    comment, role = await _load(principal, comment_id)
    _require_may_write(principal)
    if not _is_mine(principal, comment) and role != NB_OWNER:
        raise PermissionDeniedError("You can only delete your own comments.")
    await store.delete_comment(comment["id"])
    return CommentDeletedResponse()


async def _set_resolved(
    comment_id: str, principal: Principal, resolved: bool
) -> CommentThreadResponse:
    comment, role = await _load(principal, comment_id)
    _require_may_write(principal)
    root_id = comment["parent_id"] or comment["id"]
    await store.set_resolved(root_id, resolved, principal.user_id)
    thread = store.group_threads(
        [
            c
            for c in await store.list_comments(
                comment["notebook_id"], comment["target_kind"], comment["target_id"]
            )
            if c["id"] == root_id or c["parent_id"] == root_id
        ]
    )
    return await _thread_response(principal, thread[0], role)


@router.post("/comments/{comment_id}/resolve", response_model=CommentThreadResponse)
async def resolve(comment_id: str, principal: Principal = Depends(get_principal)):
    """Mark a thread resolved (anyone who can comment)."""
    return await _set_resolved(comment_id, principal, True)


@router.post("/comments/{comment_id}/reopen", response_model=CommentThreadResponse)
async def reopen(comment_id: str, principal: Principal = Depends(get_principal)):
    """Open a resolved thread again."""
    return await _set_resolved(comment_id, principal, False)
