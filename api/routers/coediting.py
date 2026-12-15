"""Real-time co-editing of notes and presence on notebooks (ADR-043).

Transport: the browser keeps one server-sent event stream open per note
(``GET /notes/{id}/collab/stream``) and sends its changes with POSTs
(``/collab/push``), batched a few times a second. SSE passes through the
Next.js proxy (a route handler, like chat streaming) and through ordinary
reverse proxies, where WebSockets through the ``/api`` rewrite do not.

Editing a note live needs editor on it; who is viewing a notebook needs
viewer. The caller is checked in a dependency, before the body is read.
"""

import asyncio
import re
from typing import Any, AsyncGenerator, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    get_principal,
    notebook_access,
    require_note_role,
)
from api.principal import KIND_ENVIRONMENT, KIND_OPEN
from api.routers._sse import sse, sse_keepalive, stream_headers
from open_notebook.coediting import hub as hubs
from open_notebook.coediting import presence
from open_notebook.coediting.hub import MAX_UPDATE_BYTES, b64decode
from open_notebook.exceptions import InvalidInputError

router = APIRouter()

KEEPALIVE_SECONDS = 15.0
# A stream ends after this long; the browser reconnects and resyncs, which
# also clears any tab that stopped reading.
MAX_STREAM_SECONDS = 3600.0
_RECORD_ID = re.compile(r"^[a-z_]+:[A-Za-z0-9_\-⟨⟩]{1,80}$")


def display_name(principal: Principal) -> str:
    if principal.display_name:
        return principal.display_name
    if principal.username:
        return principal.username
    if principal.kind == KIND_ENVIRONMENT:
        return "Admin"
    if principal.kind == KIND_OPEN:
        return "Guest"
    return "Someone"


async def note_editor(
    request: Request, principal: Principal = Depends(get_principal)
) -> Principal:
    """Editor or above on the note in the path (404 / 403 otherwise)."""
    await require_note_role(principal, request.path_params["note_id"], NB_EDITOR)
    return principal


async def note_reader(
    request: Request, principal: Principal = Depends(get_principal)
) -> Principal:
    await require_note_role(principal, request.path_params["note_id"], NB_VIEWER)
    return principal


# --- notes -------------------------------------------------------------------


class CollabPush(BaseModel):
    connection_id: str = Field(..., min_length=1, max_length=64)
    update: Optional[str] = Field(
        None, description="A Yjs update (v1), base64", max_length=MAX_UPDATE_BYTES * 2
    )
    awareness: Optional[str] = Field(
        None, description="A y-protocols awareness update, base64", max_length=16384
    )


class CollabLeave(BaseModel):
    connection_id: str = Field(..., min_length=1, max_length=64)


class CollabOk(BaseModel):
    ok: bool = True


class NoteEditorInfo(BaseModel):
    user_id: Optional[str] = None
    name: str


async def _events(
    request: Request, hub: hubs.NoteHub, editor: hubs.Editor
) -> AsyncGenerator[str, None]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + MAX_STREAM_SECONDS
    try:
        while loop.time() < deadline and not editor.dropped:
            if await request.is_disconnected():
                break
            try:
                message = await asyncio.wait_for(
                    editor.queue.get(), timeout=KEEPALIVE_SECONDS
                )
            except asyncio.TimeoutError:
                yield sse_keepalive()
                continue
            yield sse(message)
    finally:
        await hub.leave(editor)


@router.get("/notes/{note_id}/collab/stream")
async def collab_stream(
    note_id: str, request: Request, principal: Principal = Depends(note_editor)
):
    """Join the live session of a note: the merged document, then every
    change and cursor move of the other editors, as server-sent events."""
    hub = await hubs.get_hub(note_id)
    editor = hub.join(principal.user_id, display_name(principal))
    return StreamingResponse(
        _events(request, hub, editor),
        media_type="text/event-stream",
        headers=stream_headers(),
    )


@router.post("/notes/{note_id}/collab/push", response_model=CollabOk)
async def collab_push(
    note_id: str, body: CollabPush, principal: Principal = Depends(note_editor)
):
    """Send this tab's document changes and cursor to the session."""
    hub = hubs.live_hub(note_id)
    if hub is None:
        raise InvalidInputError("This editing session has ended. Reload the note.")
    editor = hub.editor(body.connection_id, principal.user_id)
    if body.update:
        hub.apply_update(editor, b64decode(body.update, MAX_UPDATE_BYTES))
    if body.awareness:
        hub.apply_awareness(editor, b64decode(body.awareness, 16384))
    return CollabOk()


@router.post("/notes/{note_id}/collab/leave", response_model=CollabOk)
async def collab_leave(
    note_id: str, body: CollabLeave, principal: Principal = Depends(note_editor)
):
    """Leave the session (closing the stream does the same)."""
    hub = hubs.live_hub(note_id)
    if hub is not None and body.connection_id in hub.editors:
        editor = hub.editors[body.connection_id]
        if editor.user_id == principal.user_id:
            await hub.leave(editor)
    return CollabOk()


@router.get("/notes/{note_id}/collab/editors", response_model=List[NoteEditorInfo])
async def collab_editors(note_id: str, principal: Principal = Depends(note_reader)):
    """Who is editing the note right now."""
    return [NoteEditorInfo(**e) for e in hubs.active_editors(note_id)]


# --- notebooks ---------------------------------------------------------------------


class PresenceBeat(BaseModel):
    client_id: str = Field(..., min_length=1, max_length=64)
    viewing: Optional[str] = Field(
        None, description="The note or source open in this tab", max_length=120
    )


class PresenceLeave(BaseModel):
    client_id: str = Field(..., min_length=1, max_length=64)


class Viewer(BaseModel):
    user_id: Optional[str] = None
    name: str
    viewing: List[str] = []
    tabs: int = 1
    is_you: bool = False


def _viewers(notebook_id: str, principal: Principal) -> List[Viewer]:
    out: List[Viewer] = []
    for person in presence.viewers(_nb(notebook_id)):
        data: Dict[str, Any] = dict(person)
        data["is_you"] = bool(principal.user_id) and (
            data.get("user_id") == principal.user_id
        )
        out.append(Viewer(**data))
    return out


def _nb(notebook_id: str) -> str:
    raw = str(notebook_id).strip()
    return raw if raw.startswith("notebook:") else f"notebook:{raw}"


@router.post("/notebooks/{notebook_id}/presence", response_model=List[Viewer])
async def presence_heartbeat(
    notebook_id: str,
    body: PresenceBeat,
    principal: Principal = notebook_access(NB_VIEWER),
):
    """This tab has the notebook open. Answers who else has."""
    viewing = body.viewing if body.viewing and _RECORD_ID.match(body.viewing) else None
    presence.heartbeat(
        _nb(notebook_id),
        body.client_id,
        principal.user_id,
        display_name(principal),
        viewing,
    )
    return _viewers(notebook_id, principal)


@router.get("/notebooks/{notebook_id}/presence", response_model=List[Viewer])
async def presence_list(
    notebook_id: str, principal: Principal = notebook_access(NB_VIEWER)
):
    """Who has the notebook open right now."""
    return _viewers(notebook_id, principal)


@router.post("/notebooks/{notebook_id}/presence/leave", response_model=CollabOk)
async def presence_leave(
    notebook_id: str,
    body: PresenceLeave,
    principal: Principal = notebook_access(NB_VIEWER),
):
    """This tab closed the notebook."""
    presence.leave(_nb(notebook_id), body.client_id, principal.user_id)
    return CollabOk()
