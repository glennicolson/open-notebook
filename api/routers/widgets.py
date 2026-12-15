"""Embeddable chat widget: management, the public chat endpoints, widget.js.

Three routers:

- ``router`` (``/api/widgets``, behind the login like every other route)
  creates, edits, rotates and revokes widgets;
- ``public_router`` (``/api/widgets/public/config`` and ``/chat``) answers a
  website visitor. These two exact paths are exempt from the login
  (``PUBLIC_WIDGET_PATHS``) and are authenticated by the widget key in the
  ``X-Widget-Key`` header plus the browser's ``Origin`` instead;
- ``script_router`` serves ``/widget.js``, the script a website embeds.

``WidgetCORSMiddleware`` gives the public paths their own CORS answer, since
the instance-wide CORS policy does not list the websites widgets live on.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.login_rate_limit import client_key
from api.permissions import (
    NB_OWNER,
    Principal,
    accessible_notebook_ids,
    acting_user_id,
    get_principal,
    notebook_roles,
    require_notebook_role,
)
from api.principal import link_principal, use_principal
from open_notebook.clients import widgets
from open_notebook.clients.answering import (
    MAX_QUESTION_CHARS,
    answer_question,
    numbered_answer,
)
from open_notebook.collab.analytics import record_view

router = APIRouter()
public_router = APIRouter()
script_router = APIRouter()

PUBLIC_PREFIX = "/api/widgets/public/"
PUBLIC_WIDGET_PATHS = [
    "/api/widgets/public/config",
    "/api/widgets/public/chat",
    "/widget.js",
]
_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "static" / "widget.js"
MAX_HISTORY = 12


# --- management ------------------------------------------------------------


class WidgetResponse(BaseModel):
    id: str
    name: str
    notebook_id: str
    notebook_name: str
    key_hint: str
    allowed_origins: List[str]
    title: Optional[str] = None
    welcome_message: Optional[str] = None
    rate_limit_per_minute: int
    daily_limit: int
    usage_count: int
    used_today: int
    last_used: Optional[str] = None
    created: Optional[str] = None


class WidgetWithKeyResponse(WidgetResponse):
    key: str = Field(..., description="Shown once; only its hash is stored")
    embed_snippet: str


class WidgetCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    notebook_id: str
    allowed_origins: List[str] = Field(
        ..., min_length=1, max_length=widgets.MAX_ORIGINS
    )
    title: Optional[str] = Field(None, max_length=100)
    welcome_message: Optional[str] = Field(None, max_length=500)
    rate_limit_per_minute: int = Field(10, ge=widgets.MIN_RATE, le=widgets.MAX_RATE)
    daily_limit: int = Field(500, ge=widgets.MIN_DAILY, le=widgets.MAX_DAILY)


class WidgetUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    allowed_origins: Optional[List[str]] = Field(
        None, min_length=1, max_length=widgets.MAX_ORIGINS
    )
    title: Optional[str] = Field(None, max_length=100)
    welcome_message: Optional[str] = Field(None, max_length=500)
    rate_limit_per_minute: Optional[int] = Field(
        None, ge=widgets.MIN_RATE, le=widgets.MAX_RATE
    )
    daily_limit: Optional[int] = Field(None, ge=widgets.MIN_DAILY, le=widgets.MAX_DAILY)


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _response(widget: widgets.Widget) -> WidgetResponse:
    return WidgetResponse(
        id=widget.id,
        name=widget.name,
        notebook_id=widget.notebook,
        notebook_name=widget.notebook_name,
        key_hint=widget.key_hint,
        allowed_origins=widget.allowed_origins,
        title=widget.title,
        welcome_message=widget.welcome_message,
        rate_limit_per_minute=widget.rate_limit_per_minute,
        daily_limit=widget.daily_limit,
        usage_count=widget.usage_count,
        used_today=widget.used_today(_today()),
        last_used=str(widget.last_used) if widget.last_used else None,
        created=str(widget.created) if widget.created else None,
    )


def _public_base(request: Request) -> str:
    from api.routers.podcast_feeds import public_base_url

    return public_base_url(request)


def embed_snippet(base_url: str, key: str) -> str:
    return f'<script src="{base_url}/widget.js" data-widget-key="{key}" async></script>'


def _with_key(
    widget: widgets.Widget, key: str, request: Request
) -> WidgetWithKeyResponse:
    return WidgetWithKeyResponse(
        **_response(widget).model_dump(),
        key=key,
        embed_snippet=embed_snippet(_public_base(request), key),
    )


@router.get("/widgets", response_model=List[WidgetResponse])
async def list_widgets(principal: Principal = Depends(get_principal)):
    """Widgets of the notebooks the caller owns (admins: all of them)."""
    rows = await widgets.list_widgets()
    readable = await accessible_notebook_ids(principal)
    candidates = [w for w in rows if readable is None or str(w.notebook) in readable]
    roles = await notebook_roles(principal, [str(w.notebook) for w in candidates])
    return [_response(w) for w in candidates if roles.get(str(w.notebook)) == NB_OWNER]


async def _owned_widget(principal: Principal, widget_id: str) -> widgets.Widget:
    """A widget answers questions about its notebook in public: managing it is
    for the notebook's owner (and admins)."""
    widget = await widgets.get_widget(widget_id)
    await require_notebook_role(principal, str(widget.notebook), NB_OWNER)
    return widget


@router.post("/widgets", response_model=WidgetWithKeyResponse, status_code=201)
async def create_widget(
    body: WidgetCreate, request: Request, principal: Principal = Depends(get_principal)
):
    await require_notebook_role(principal, body.notebook_id, NB_OWNER)
    widget, key = await widgets.create_widget(
        **body.model_dump(), created_by=acting_user_id(principal)
    )
    return _with_key(widget, key, request)


@router.get("/widgets/{widget_id}", response_model=WidgetResponse)
async def get_widget(widget_id: str, principal: Principal = Depends(get_principal)):
    return _response(await _owned_widget(principal, widget_id))


@router.patch("/widgets/{widget_id}", response_model=WidgetResponse)
async def update_widget(
    widget_id: str, body: WidgetUpdate, principal: Principal = Depends(get_principal)
):
    await _owned_widget(principal, widget_id)
    return _response(
        await widgets.update_widget(widget_id, body.model_dump(exclude_unset=True))
    )


@router.post("/widgets/{widget_id}/rotate", response_model=WidgetWithKeyResponse)
async def rotate_widget_key(
    widget_id: str, request: Request, principal: Principal = Depends(get_principal)
):
    await _owned_widget(principal, widget_id)
    widget, key = await widgets.rotate_key(widget_id)
    return _with_key(widget, key, request)


@router.delete("/widgets/{widget_id}")
async def revoke_widget(widget_id: str, principal: Principal = Depends(get_principal)):
    await _owned_widget(principal, widget_id)
    await widgets.delete_widget(widget_id)
    return {"message": "Widget revoked"}


# --- public ----------------------------------------------------------------


class PublicConfigResponse(BaseModel):
    title: str
    welcome_message: str
    notebook_name: str


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=MAX_QUESTION_CHARS * 2)


class PublicChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=MAX_QUESTION_CHARS)
    history: List[HistoryTurn] = Field(default_factory=list, max_length=40)


class PublicCitation(BaseModel):
    number: int
    title: str


class PublicChatResponse(BaseModel):
    answer: str
    citations: List[PublicCitation]


async def _widget_for(request: Request) -> widgets.Widget:
    return await widgets.authenticate(
        request.headers.get("x-widget-key"), request.headers.get("origin")
    )


@public_router.get("/widgets/public/config", response_model=PublicConfigResponse)
async def public_config(request: Request):
    widget = await _widget_for(request)
    # One view each time a page loads the widget: a count per day, nothing
    # about the visitor (usage analytics).
    await record_view("widget", str(widget.id), str(widget.notebook))
    return PublicConfigResponse(
        title=widget.title or widget.notebook_name or "Ask",
        welcome_message=widget.welcome_message or "",
        notebook_name=widget.notebook_name,
    )


@public_router.post("/widgets/public/chat", response_model=PublicChatResponse)
async def public_chat(body: PublicChatRequest, request: Request):
    widget = await _widget_for(request)
    today = _today()
    widgets.enforce_rate_limits(widget, client_key(request), today)
    # A widget key reads its one notebook and nothing else, whatever the
    # code below searches (open_notebook.access).
    with use_principal(link_principal(str(widget.notebook))):
        result = await answer_question(
            body.message,
            [widget.notebook],
            feature="widget",
            history=[t.model_dump() for t in body.history[-MAX_HISTORY:]],
        )
    await widgets.record_use(widget, today)
    refs = [c.ref for c in result.citations]
    return PublicChatResponse(
        answer=numbered_answer(result.answer, refs),
        citations=[
            PublicCitation(number=i + 1, title=c.title)
            for i, c in enumerate(result.citations)
        ],
    )


@script_router.get("/widget.js", include_in_schema=False)
async def widget_script():
    return Response(
        content=_SCRIPT_PATH.read_text(encoding="utf-8"),
        media_type="application/javascript; charset=utf-8",
        headers={
            "Cache-Control": "public, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "cross-origin",
        },
    )


# --- CORS for the public paths --------------------------------------------


class WidgetCORSMiddleware:
    """CORS for ``/api/widgets/public/*``, whatever the instance-wide policy.

    The answer reflects the request's Origin without credentials. That is not
    the access check: the route refuses any origin the widget does not list
    (``widgets.authenticate``), so a disallowed site gets a 401 it may read
    and nothing else. Other paths pass through untouched.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not str(scope.get("path", "")).startswith(
            PUBLIC_PREFIX
        ):
            await self.app(scope, receive, send)
            return
        origin = ""
        for name, value in scope.get("headers") or []:
            if name == b"origin":
                origin = value.decode("latin-1")
        cors = [
            (b"access-control-allow-origin", origin.encode("latin-1") or b"*"),
            (b"vary", b"Origin"),
        ]
        if scope.get("method") == "OPTIONS":
            response = Response(
                status_code=204,
                headers={
                    "Access-Control-Allow-Methods": "GET, POST",
                    "Access-Control-Allow-Headers": "content-type, x-widget-key",
                    "Access-Control-Max-Age": "600",
                },
            )
            response.raw_headers.extend(cors)
            await response(scope, receive, send)
            return

        async def send_with_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                drop = {
                    b"access-control-allow-origin",
                    b"access-control-allow-credentials",
                    b"vary",
                }
                headers = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.lower() not in drop
                ]
                message = {**message, "headers": headers + cors}
            await send(message)

        await self.app(scope, receive, send_with_cors)
