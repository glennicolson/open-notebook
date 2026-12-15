"""Endpoints for the apps outside the web UI (ADR-041).

Browser extension, Obsidian plugin, Emacs package, desktop and mobile apps use
these, authenticated like every other route (``Authorization: Bearer`` with an
access key or a session token). They are small on purpose: a connection
check, a one-shot answer with resolved citations, a capture that queues a
source, and a feed of finished jobs for desktop notifications.
"""

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, model_validator

from open_notebook.clients import activity
from open_notebook.clients.answering import (
    MAX_QUESTION_CHARS,
    answer_question,
    web_path_for,
)
from open_notebook.clients.capture import MAX_TEXT_CHARS, capture

router = APIRouter()

API_VERSION = "1"


class PingResponse(BaseModel):
    ok: bool
    api_version: str
    server_time: str


class ClientAskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_CHARS)
    notebook_ids: Optional[List[str]] = Field(None, max_length=50)
    notebook_id: Optional[str] = None
    model_id: Optional[str] = None

    def scope(self) -> List[str]:
        ids = list(self.notebook_ids or [])
        if self.notebook_id:
            ids.append(self.notebook_id)
        return [i for i in dict.fromkeys(ids) if i]


class NotebookRef(BaseModel):
    id: str
    name: str


class CitationResponse(BaseModel):
    ref: str
    kind: str
    id: str
    title: str
    notebooks: List[NotebookRef] = Field(default_factory=list)
    web_path: str


class ClientAskResponse(BaseModel):
    answer: str
    citations: List[CitationResponse]
    context_items: int


class CaptureRequest(BaseModel):
    notebook_id: str = Field(..., min_length=1, max_length=200)
    url: Optional[str] = Field(None, max_length=4096)
    text: Optional[str] = Field(None, max_length=MAX_TEXT_CHARS)
    title: Optional[str] = Field(None, max_length=500)
    page_url: Optional[str] = Field(None, max_length=4096)

    @model_validator(mode="after")
    def _one_kind(self) -> "CaptureRequest":
        if bool((self.url or "").strip()) == bool((self.text or "").strip()):
            raise ValueError("Send either url or text")
        return self


class CaptureResponse(BaseModel):
    source_id: str
    notebook_id: str
    status: str
    web_path: str


class ActivityEvent(BaseModel):
    kind: str
    id: str
    title: str
    status: str
    finished_at: str
    web_path: str


class ActivityResponse(BaseModel):
    now: str
    events: List[ActivityEvent]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


@router.get("/clients/ping", response_model=PingResponse)
async def ping():
    """Connection test for client apps: answers only with a valid credential."""
    return PingResponse(ok=True, api_version=API_VERSION, server_time=_iso(_now()))


@router.post("/clients/ask", response_model=ClientAskResponse)
async def ask(request: ClientAskRequest):
    """Answer one question from the library or some notebooks, with citations."""
    result = await answer_question(
        request.question,
        request.scope(),
        model_id=request.model_id,
        feature="clients",
    )
    return ClientAskResponse(**result.as_dict())


@router.post("/clients/capture", response_model=CaptureResponse)
async def capture_source(request: CaptureRequest):
    """Add a link or some text to a notebook; processing runs in the background."""
    source_id = await capture(
        request.notebook_id,
        url=request.url,
        text=request.text,
        title=request.title,
        page_url=request.page_url,
    )
    return CaptureResponse(
        source_id=source_id,
        notebook_id=request.notebook_id,
        status="queued",
        web_path=web_path_for(source_id),
    )


@router.get("/clients/activity", response_model=ActivityResponse)
async def recent_activity(
    since: Optional[str] = Query(None, description="ISO 8601; the previous `now`"),
):
    """Sources, podcasts and Studio artifacts that finished since `since`."""
    now = _now()
    events = await activity.finished_since(activity.parse_since(since, now))
    return ActivityResponse(now=_iso(now), events=[ActivityEvent(**e) for e in events])
