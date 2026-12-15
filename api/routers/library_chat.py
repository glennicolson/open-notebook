"""Library chat: chat sessions scoped to several notebooks.

Sessions are ordinary chat sessions (same graph, same checkpointer, same
streaming protocol as notebook chat, ADR-015/018) that carry a `scope` and
build their context by retrieval for every question.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from api.permissions import (
    Principal,
    accessible_notebook_ids,
    acting_user_id,
    caller,
    can_see_chat_session,
    get_principal,
    scope_notebook_ids,
    set_owner,
)
from api.routers import _chat_turns
from api.routers._chat_shared import (
    ChatMessage,
    SuccessResponse,
    chat_session_owners,
    extract_chat_messages,
    has_accounts,
    normalize_record_id,
)
from api.routers.chat import ExecuteChatRequest, stream_turn
from open_notebook.chat.pipeline import TurnOptions, prepare_turn
from open_notebook.chat.settings import effective_settings
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from open_notebook.graphs.chat import graph as chat_graph
from open_notebook.library_chat import (
    LibraryChatSession,
    LibraryScope,
    build_library_context,
    list_library_sessions,
    resolve_scope,
)

router = APIRouter()


class CreateLibrarySessionRequest(BaseModel):
    title: Optional[str] = Field(None, max_length=200)
    scope: LibraryScope = Field(default_factory=LibraryScope)
    model_override: Optional[str] = None


class UpdateLibrarySessionRequest(BaseModel):
    title: Optional[str] = Field(None, max_length=200)
    scope: Optional[LibraryScope] = None
    model_override: Optional[str] = None


class LibrarySessionResponse(BaseModel):
    id: str
    title: str
    scope: LibraryScope
    created: str
    updated: str
    model_override: Optional[str] = None


class LibrarySessionWithMessagesResponse(LibrarySessionResponse):
    messages: List[ChatMessage] = Field(default_factory=list)
    generating: bool = Field(
        False, description="An answer is still being generated in the background"
    )
    notebook_ids: Optional[List[str]] = Field(
        None, description="Notebooks the scope matches now; null = whole library"
    )


class LibraryContextRequest(BaseModel):
    scope: LibraryScope = Field(default_factory=LibraryScope)
    question: str = Field(..., min_length=1)


class LibraryContextResponse(BaseModel):
    context: Dict[str, Any]
    source_count: int
    note_count: int


class LibraryExecuteRequest(BaseModel):
    session_id: str
    message: str = Field(..., min_length=1)
    model_override: Optional[str] = None
    options: Optional[TurnOptions] = None
    replace_last_turn: bool = False


def _response(session: LibraryChatSession) -> LibrarySessionResponse:
    return LibrarySessionResponse(
        id=session.id or "",
        title=session.title or "",
        scope=LibraryScope(**(session.scope or {})),
        created=str(session.created),
        updated=str(session.updated),
        model_override=session.model_override,
    )


async def _get(
    session_id: str, principal: Any = None, write: bool = False
) -> LibraryChatSession:
    """
    The caller's library chat session. Chats are personal (ADR-029): someone
    else's answers 404. What the scope reaches is limited when it is used
    (``_scoped_context``), so losing access to a notebook never locks the
    owner out of their own chat.
    """
    principal = caller(principal)
    full_id = normalize_record_id("chat_session", session_id)
    session = await LibraryChatSession.get(full_id)
    if not session or session.scope is None:
        # A notebook chat session is not a library chat.
        raise NotFoundError("Library chat session not found")
    if has_accounts(principal):
        owners = await chat_session_owners([full_id])
        if not can_see_chat_session(principal, owners.get(full_id)):
            raise NotFoundError("Library chat session not found")
    if write and not principal.can_write:
        raise PermissionDeniedError("This access key can only read.")
    return session


async def _check_scope(principal: Principal, scope: LibraryScope) -> None:
    """Notebooks named in a scope must each be readable (else 404)."""
    if scope.kind == "notebooks":
        await scope_notebook_ids(principal, scope.notebook_ids)


async def _scoped_context(
    principal: Principal, question: str, scope: LibraryScope
) -> Dict[str, Any]:
    """
    ``build_library_context`` limited to the notebooks the caller can read: a
    tag, a collection or the whole library never reaches further than that.
    """
    allowed = await accessible_notebook_ids(principal)
    if allowed is None:
        return await build_library_context(question, scope)
    await _check_scope(principal, scope)
    resolved = await resolve_scope(scope)
    wanted = sorted(allowed if resolved is None else set(resolved) & allowed)
    if not wanted:
        if not (question or "").strip():
            raise InvalidInputError("Message cannot be empty")
        return {"sources": [], "notes": [], "scope": scope.model_dump()}
    context = await build_library_context(
        question, LibraryScope(kind="notebooks", notebook_ids=wanted)
    )
    context["scope"] = scope.model_dump()
    return context


@router.get("/library-chat/sessions", response_model=List[LibrarySessionResponse])
async def get_library_sessions(principal: Principal = Depends(get_principal)):
    """List the caller's library chat sessions, most recently used first."""
    principal = caller(principal)
    sessions = await list_library_sessions()
    owners = (
        await chat_session_owners(str(s.id) for s in sessions if s.id)
        if has_accounts(principal)
        else {}
    )
    return [
        _response(s)
        for s in sessions
        if can_see_chat_session(principal, owners.get(str(s.id)))
    ]


@router.post("/library-chat/sessions", response_model=LibrarySessionResponse)
async def create_library_session(
    request: CreateLibrarySessionRequest,
    principal: Principal = Depends(get_principal),
):
    """Create a chat session scoped to notebooks, a tag, a collection or everything."""
    principal = caller(principal)
    if not principal.can_write:
        raise PermissionDeniedError("This access key can only read.")
    await _check_scope(principal, request.scope)
    await resolve_scope(request.scope)  # rejects unknown notebooks/collections
    session = LibraryChatSession(
        title=request.title or "Library chat",
        scope=request.scope.model_dump(),
        model_override=request.model_override,
    )
    await session.save()
    await set_owner(str(session.id), principal)
    return _response(session)


@router.get(
    "/library-chat/sessions/{session_id}",
    response_model=LibrarySessionWithMessagesResponse,
)
async def get_library_session(
    session_id: str, principal: Principal = Depends(get_principal)
):
    """One library chat session with its messages."""
    principal = caller(principal)
    session = await _get(session_id, principal)
    state = await chat_graph.aget_state(
        config=RunnableConfig(configurable={"thread_id": session.id}),
    )
    messages: List[ChatMessage] = []
    if state and state.values and "messages" in state.values:
        messages = extract_chat_messages(state.values["messages"])
    base = _response(session)
    try:
        notebook_ids = await resolve_scope(base.scope)
    except NotFoundError:
        notebook_ids = []  # the collection or a notebook was deleted since
    allowed = await accessible_notebook_ids(principal)
    if allowed is not None:
        notebook_ids = sorted(
            allowed if notebook_ids is None else set(notebook_ids) & allowed
        )
    return LibrarySessionWithMessagesResponse(
        **base.model_dump(),
        messages=messages,
        notebook_ids=notebook_ids,
        generating=_chat_turns.is_generating(session.id or ""),
    )


@router.put(
    "/library-chat/sessions/{session_id}", response_model=LibrarySessionResponse
)
async def update_library_session(
    session_id: str,
    request: UpdateLibrarySessionRequest,
    principal: Principal = Depends(get_principal),
):
    """Rename a session, change its scope or its model."""
    principal = caller(principal)
    session = await _get(session_id, principal, write=True)
    fields = request.model_dump(exclude_unset=True)
    if "title" in fields and request.title:
        session.title = request.title
    if request.scope is not None:
        await _check_scope(principal, request.scope)
        await resolve_scope(request.scope)
        session.scope = request.scope.model_dump()
    if "model_override" in fields:
        session.model_override = request.model_override
    await session.save()
    return _response(session)


@router.delete("/library-chat/sessions/{session_id}", response_model=SuccessResponse)
async def delete_library_session(
    session_id: str, principal: Principal = Depends(get_principal)
):
    """Delete a library chat session and its messages."""
    session = await _get(session_id, principal, write=True)
    await session.delete()
    return SuccessResponse(success=True, message="Session deleted successfully")


@router.post("/library-chat/context", response_model=LibraryContextResponse)
async def preview_library_context(
    request: LibraryContextRequest, principal: Principal = Depends(get_principal)
):
    """What a question would retrieve within a scope (no model call)."""
    context = await _scoped_context(caller(principal), request.question, request.scope)
    return LibraryContextResponse(
        context=context,
        source_count=len(context["sources"]),
        note_count=len(context["notes"]),
    )


@router.post("/library-chat/execute/stream")
async def execute_library_chat_stream(
    request: LibraryExecuteRequest,
    http_request: Request,
    principal: Principal = Depends(get_principal),
):
    """Answer one message as SSE, with context retrieved from the session's scope.

    Same frames as `/chat/execute/stream` (`user_message`, `token`, `complete`,
    `error`). Retrieval happens before the stream opens, so a bad scope is an
    HTTP error rather than a broken stream.
    """
    principal = caller(principal)
    session = await _get(request.session_id, principal, write=True)
    scope = LibraryScope(**(session.scope or {}))
    try:
        context = await _scoped_context(principal, request.message, scope)
    except NotFoundError:
        # The scope names something that no longer exists: answer without context
        # rather than fail the turn.
        context = {"sources": [], "notes": [], "scope": scope.model_dump()}
    model_override = (
        request.model_override
        if request.model_override is not None
        else session.model_override
    )
    prepared = await prepare_turn(
        question=request.message,
        context=context,
        notebook_id=None,
        session_id=session.id,
        options=request.options,
        explicit_model=model_override,
        library=True,
        user=acting_user_id(),
    )
    prepared.context = _for_model(context)
    execute = ExecuteChatRequest(
        session_id=session.id or "",
        message=request.message,
        context=prepared.context,
        model_override=request.model_override,
        options=request.options,
        replace_last_turn=request.replace_last_turn,
    )
    background = (await effective_settings(None)).background_completion
    return await stream_turn(
        execute,
        http_request,
        session.id or "",
        session,
        None,
        prepared.model_id,
        prepared,
        background=background,
    )


def _for_model(context: Dict[str, Any]) -> Dict[str, Any]:
    """The context as the model reads it: notebook names, not notebook ids.

    Shown a notebook id, a model brackets it like a citation
    (`[notebook:…]`), which cites nothing and renders as a dead reference.
    """

    def strip(item: Any) -> Any:
        if isinstance(item, dict):
            # Scores are shown beside the answer, not given to the model.
            return {
                k: v for k, v in item.items() if k not in ("notebook_ids", "scores")
            }
        return item

    return {
        **context,
        "sources": [strip(s) for s in context.get("sources") or []],
        "notes": [strip(n) for n in context.get("notes") or []],
    }
