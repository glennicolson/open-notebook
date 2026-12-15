"""Deep research runs and scheduled research."""

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    accessible_notebook_ids,
    acting_user_id,
    caller,
    can_see_chat_session,
    get_principal,
    notebook_access,
    require_notebook_role,
)
from open_notebook.database.repository import ensure_record_id
from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from open_notebook.research import schedules, service

router = APIRouter()


def _mine(principal: Principal, row: Dict[str, Any]) -> bool:
    """Research runs and schedules are personal, like chats: their author's
    (admins also see those made before accounts)."""
    owner = row.get("created_by")
    return can_see_chat_session(principal, str(owner) if owner else None)


async def _run_for(principal: Principal, run_id: str, needed: str) -> Dict[str, Any]:
    run = await service.get_run(run_id)
    if not _mine(principal, run):
        raise NotFoundError("Research run not found")
    await require_notebook_role(principal, str(run["notebook"]), needed)
    return run


async def _schedule_for(
    principal: Principal, schedule_id: str, needed: str = NB_EDITOR
) -> Dict[str, Any]:
    row = await schedules.get_schedule(schedule_id)
    if not (_mine(principal, row) or caller(principal).is_admin):
        raise NotFoundError("Schedule not found")
    await require_notebook_role(principal, str(row["notebook"]), needed)
    return row


def _check_delivery(principal: Principal, body: "ScheduleBody") -> None:
    """Email leaves the app: only admins may send research results by email."""
    if body.deliver and body.deliver.email_to and not caller(principal).is_admin:
        raise PermissionDeniedError(
            "Only an admin can have research results sent by email."
        )


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if isinstance(value, datetime) else str(value)


class ResearchConfig(BaseModel):
    breadth: int = Field(3, ge=1, le=6, description="Searches per round")
    depth: int = Field(2, ge=1, le=4, description="Rounds of follow-up searches")
    time_budget_minutes: int = Field(10, ge=1, le=60)
    max_pages: int = Field(12, ge=1, le=40, description="Pages read at most")
    pages_per_query: int = Field(2, ge=1, le=5)
    use_web: bool = True
    use_library: bool = True
    providers: Optional[List[str]] = None
    model_id: Optional[str] = None
    auto_add_sources: int = Field(
        0, ge=0, le=20, description="Add the N most-cited pages as sources"
    )
    language: Optional[str] = Field(None, max_length=40)


class ResearchStart(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    config: ResearchConfig = Field(default_factory=ResearchConfig)


class ResearchStep(BaseModel):
    at: Optional[str] = None
    stage: str
    message: str
    detail: Optional[Dict[str, Any]] = None


class ResearchPage(BaseModel):
    kind: str
    id: str
    url: str
    title: str
    snippet: Optional[str] = None
    notes: Optional[str] = None
    query: Optional[str] = None
    added_source_id: Optional[str] = None


class ResearchRunResponse(BaseModel):
    id: str
    notebook_id: str
    question: str
    config: Dict[str, Any] = {}
    status: str
    plan: List[str] = []
    steps: Optional[List[ResearchStep]] = None
    pages: Optional[List[ResearchPage]] = None
    page_count: int = 0
    report: Optional[str] = None
    report_note_id: Optional[str] = None
    error: Optional[str] = None
    schedule_id: Optional[str] = None
    created: Optional[str] = None
    updated: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None


def _run_response(row: Dict[str, Any], full: bool) -> ResearchRunResponse:
    pages = row.get("pages")
    return ResearchRunResponse(
        id=str(row["id"]),
        notebook_id=str(row.get("notebook") or ""),
        question=row.get("question") or "",
        config=dict(row.get("config") or {}),
        status=row.get("status") or "queued",
        plan=list(row.get("plan") or []),
        steps=[ResearchStep(**s) for s in row.get("steps") or []] if full else None,
        pages=[ResearchPage(**p) for p in pages or []] if full else None,
        page_count=int(row.get("page_count") or len(pages or [])),
        report=row.get("report") if full else None,
        report_note_id=str(row["report_note"]) if row.get("report_note") else None,
        error=row.get("error"),
        schedule_id=row.get("schedule"),
        created=_iso(row.get("created")),
        updated=_iso(row.get("updated")),
        started_at=_iso(row.get("started_at")),
        finished_at=_iso(row.get("finished_at")),
    )


async def _submit(command_name: str, args: Dict[str, Any]) -> Optional[str]:
    from surreal_commands import submit_command

    import commands.agents_commands  # noqa: F401  (registers the commands)

    command_id = await asyncio.to_thread(
        submit_command, "open_notebook", command_name, args
    )
    return str(command_id) if command_id else None


@router.post("/notebooks/{notebook_id}/research", response_model=ResearchRunResponse)
async def start_research(
    notebook_id: str,
    body: ResearchStart,
    principal: Principal = notebook_access(NB_EDITOR),
):
    """Start a deep research run in the background."""
    await Notebook.get(notebook_id)
    run = await service.create_run(
        notebook_id,
        body.question,
        body.config.model_dump(),
        created_by=acting_user_id(principal),
    )
    run_id = str(run["id"])
    try:
        command_id = await _submit("deep_research", {"run_id": run_id})
    except Exception:
        await service.update_run(
            run_id, status="failed", error="The research could not be queued"
        )
        raise
    if command_id:
        await service.update_run(run_id, command=ensure_record_id(command_id))
    return _run_response(await service.get_run(run_id), full=True)


@router.get(
    "/notebooks/{notebook_id}/research", response_model=List[ResearchRunResponse]
)
async def list_research(
    notebook_id: str, principal: Principal = notebook_access(NB_VIEWER)
):
    await Notebook.get(notebook_id)
    return [
        _run_response(r, full=False)
        for r in await service.list_runs(notebook_id)
        if _mine(principal, r)
    ]


@router.get("/research/runs/{run_id}", response_model=ResearchRunResponse)
async def get_research(run_id: str, principal: Principal = Depends(get_principal)):
    return _run_response(await _run_for(principal, run_id, NB_VIEWER), full=True)


@router.post("/research/runs/{run_id}/cancel", response_model=ResearchRunResponse)
async def cancel_research(run_id: str, principal: Principal = Depends(get_principal)):
    await _run_for(principal, run_id, NB_VIEWER)
    return _run_response(await service.request_cancel(run_id), full=True)


@router.delete("/research/runs/{run_id}")
async def delete_research(run_id: str, principal: Principal = Depends(get_principal)):
    await _run_for(principal, run_id, NB_VIEWER)
    await service.delete_run(run_id)
    return {"message": "Research deleted"}


class AddPagesRequest(BaseModel):
    urls: List[str] = Field(..., min_length=1, max_length=40)


class AddPagesResponse(BaseModel):
    added: List[Dict[str, str]]
    skipped: List[Dict[str, str]]


@router.post("/research/runs/{run_id}/add-sources", response_model=AddPagesResponse)
async def add_research_pages(
    run_id: str, body: AddPagesRequest, principal: Principal = Depends(get_principal)
):
    """Add chosen pages of a run as sources (public addresses only)."""
    await _run_for(principal, run_id, NB_EDITOR)
    return AddPagesResponse(**await service.add_pages_as_sources(run_id, body.urls))


# --- schedules ---------------------------------------------------------------------


class ScheduleSpec(BaseModel):
    kind: Literal["interval", "daily", "weekly", "cron"]
    minutes: Optional[int] = None
    time: Optional[str] = None
    weekday: Optional[int] = None
    expr: Optional[str] = Field(None, max_length=120)


class DeliverOptions(BaseModel):
    podcast: bool = False
    episode_profile: Optional[str] = None
    email_to: List[str] = Field(default_factory=list, max_length=20)
    add_sources: int = Field(0, ge=0, le=10)


class ScheduleBody(BaseModel):
    name: Optional[str] = Field(None, max_length=100)
    notebook_id: Optional[str] = None
    query: Optional[str] = Field(None, max_length=2000)
    mode: Optional[Literal["deep", "search"]] = None
    config: Optional[ResearchConfig] = None
    spec: Optional[ScheduleSpec] = None
    timezone: Optional[str] = Field(None, max_length=64)
    enabled: Optional[bool] = None
    deliver: Optional[DeliverOptions] = None


class ScheduleResponse(BaseModel):
    id: str
    name: str
    notebook_id: str
    query: str
    mode: str
    config: Dict[str, Any] = {}
    spec: Dict[str, Any] = {}
    timezone: str = "UTC"
    enabled: bool = True
    deliver: Dict[str, Any] = {}
    next_run_at: Optional[str] = None
    last_run_at: Optional[str] = None
    last_status: str = "never"
    last_error: Optional[str] = None
    last_note_id: Optional[str] = None
    last_run_id: Optional[str] = None


async def _schedule_response(row: Dict[str, Any]) -> ScheduleResponse:
    return ScheduleResponse(
        id=str(row["id"]),
        name=row["name"],
        notebook_id=str(row["notebook"]),
        query=row["query"],
        mode=row.get("mode") or "deep",
        config=dict(row.get("config") or {}),
        spec=dict(row.get("spec") or {}),
        timezone=row.get("timezone") or "UTC",
        enabled=bool(row.get("enabled", True)),
        deliver=dict(row.get("deliver") or {}),
        next_run_at=_iso(await schedules.next_run_at(str(row["id"]))),
        last_run_at=_iso(row.get("last_run_at")),
        last_status=row.get("last_status") or "never",
        last_error=row.get("last_error"),
        last_note_id=str(row["last_note"]) if row.get("last_note") else None,
        last_run_id=str(row["last_run"]) if row.get("last_run") else None,
    )


def _schedule_data(body: ScheduleBody) -> Dict[str, Any]:
    data = body.model_dump(exclude_unset=True)
    if body.spec is not None:
        data["spec"] = body.spec.model_dump(exclude_none=True)
    return data


@router.get("/research/schedules", response_model=List[ScheduleResponse])
async def list_research_schedules(
    notebook_id: Optional[str] = None, principal: Principal = Depends(get_principal)
):
    if notebook_id:
        await require_notebook_role(principal, notebook_id, NB_VIEWER)
    readable = await accessible_notebook_ids(principal)
    return [
        await _schedule_response(r)
        for r in await schedules.list_schedules(notebook_id)
        if (readable is None or str(r["notebook"]) in readable)
        and (_mine(principal, r) or caller(principal).is_admin)
    ]


@router.post("/research/schedules", response_model=ScheduleResponse)
async def create_research_schedule(
    body: ScheduleBody, principal: Principal = Depends(get_principal)
):
    if not body.spec:
        raise InvalidInputError("Choose when the research runs")
    if not body.notebook_id:
        raise InvalidInputError("Choose the notebook the research runs in")
    await require_notebook_role(principal, body.notebook_id, NB_EDITOR)
    _check_delivery(principal, body)
    row = await schedules.save_schedule(
        _schedule_data(body), created_by=acting_user_id(principal)
    )
    return await _schedule_response(row)


@router.get("/research/schedules/{schedule_id}", response_model=ScheduleResponse)
async def get_research_schedule(
    schedule_id: str, principal: Principal = Depends(get_principal)
):
    return await _schedule_response(
        await _schedule_for(principal, schedule_id, NB_VIEWER)
    )


@router.put("/research/schedules/{schedule_id}", response_model=ScheduleResponse)
async def update_research_schedule(
    schedule_id: str, body: ScheduleBody, principal: Principal = Depends(get_principal)
):
    await _schedule_for(principal, schedule_id)
    if body.notebook_id:
        await require_notebook_role(principal, body.notebook_id, NB_EDITOR)
    _check_delivery(principal, body)
    row = await schedules.save_schedule(_schedule_data(body), schedule_id=schedule_id)
    return await _schedule_response(row)


@router.delete("/research/schedules/{schedule_id}")
async def delete_research_schedule(
    schedule_id: str, principal: Principal = Depends(get_principal)
):
    await _schedule_for(principal, schedule_id)
    await schedules.delete_schedule(schedule_id)
    return {"message": "Schedule deleted"}


@router.post("/research/schedules/{schedule_id}/run")
async def run_research_schedule_now(
    schedule_id: str, principal: Principal = Depends(get_principal)
):
    """Run now ("Run now" ignores the enabled switch)."""
    await _schedule_for(principal, schedule_id)
    command_id = await _submit(
        "run_scheduled_research", {"schedule_id": schedule_id, "trigger": "manual"}
    )
    return {"command_id": command_id}
