"""Feeds (watchers) and briefings of a notebook.

Permissions (ADR-029, api/permissions.py): reading a notebook's feeds and
briefing needs viewer on it; creating, changing, pausing, running and
deleting them needs editor. A folder feed reads the server's own folders, so
only an admin may create or change one. A feed without a notebook is
admin-only.
"""

import asyncio
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.permissions import (
    NB_EDITOR,
    NB_VIEWER,
    Principal,
    caller,
    get_principal,
    require_notebook_role,
)
from open_notebook.briefings import service as briefings
from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import NotFoundError, PermissionDeniedError
from open_notebook.scheduler import store as schedule_store
from open_notebook.scheduler.runner import scheduler_mode
from open_notebook.watchers import service as watchers
from open_notebook.watchers.folder import allowed_watch_dirs

router = APIRouter()


class WatcherCreate(BaseModel):
    kind: Literal["rss", "folder", "zotero"]
    name: str = Field(..., min_length=1, max_length=120)
    url: Optional[str] = Field(None, description="Feed URL (kind rss)")
    path: Optional[str] = Field(None, description="Folder to watch (kind folder)")
    library_type: Optional[Literal["user", "group"]] = None
    library_id: Optional[str] = None
    collection_key: Optional[str] = None
    api_key: Optional[str] = Field(
        None, description="Zotero API key. Stored encrypted and never returned."
    )
    interval_minutes: int = 60
    max_items: int = 10


class WatcherUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    url: Optional[str] = None
    path: Optional[str] = None
    library_type: Optional[Literal["user", "group"]] = None
    library_id: Optional[str] = None
    collection_key: Optional[str] = None
    api_key: Optional[str] = None
    interval_minutes: Optional[int] = None
    max_items: Optional[int] = None


class WatcherResponse(BaseModel):
    id: str
    notebook_id: str
    kind: str
    name: str
    config: Dict[str, Any]
    has_api_key: bool
    interval_minutes: int
    max_items: int
    paused: bool
    last_run_at: Optional[str] = None
    last_status: str
    last_error: Optional[str] = None
    last_added: int = 0
    total_added: int = 0
    next_run_at: Optional[str] = None
    created: Optional[str] = None


class WatcherOptionsResponse(BaseModel):
    folder_watching_enabled: bool
    watch_dirs: List[str]
    scheduler: str


class BriefingUpdate(BaseModel):
    enabled: Optional[bool] = None
    frequency: Optional[Literal["daily", "weekly"]] = None
    time: Optional[str] = Field(None, description="HH:MM, 24-hour, in the timezone")
    weekday: Optional[int] = Field(None, ge=0, le=6, description="0 = Monday")
    timezone: Optional[str] = Field(None, description="IANA timezone name")
    skip_when_empty: Optional[bool] = None
    make_podcast: Optional[bool] = None
    episode_profile: Optional[str] = None


class BriefingResponse(BaseModel):
    id: Optional[str] = None
    notebook_id: str
    enabled: bool
    frequency: str
    time: str
    weekday: int
    timezone: str
    skip_when_empty: bool
    make_podcast: bool
    episode_profile: Optional[str] = None
    last_briefing_at: Optional[str] = None
    last_run_at: Optional[str] = None
    last_status: str
    last_error: Optional[str] = None
    last_note_id: Optional[str] = None
    next_run_at: Optional[str] = None


class RunResponse(BaseModel):
    command_id: Optional[str] = None


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


async def _watcher_response(row: Dict[str, Any]) -> WatcherResponse:
    schedule = await schedule_store.get_schedule_for(str(row["id"]))
    next_run = (
        schedule.get("next_run_at") if schedule and schedule.get("enabled") else None
    )
    return WatcherResponse(
        id=str(row["id"]),
        notebook_id=str(row["notebook"]),
        kind=row["kind"],
        name=row["name"],
        config=dict(row.get("config") or {}),
        # The key itself never leaves the server.
        has_api_key=bool(row.get("secret")),
        interval_minutes=int(row.get("interval_minutes") or 60),
        max_items=int(row.get("max_items") or 10),
        paused=bool(row.get("paused")),
        last_run_at=_iso(row.get("last_run_at")),
        last_status=row.get("last_status") or "never",
        last_error=row.get("last_error"),
        last_added=int(row.get("last_added") or 0),
        total_added=int(row.get("total_added") or 0),
        next_run_at=_iso(next_run),
        created=_iso(row.get("created")),
    )


def _config_from(body: Any) -> Dict[str, Any]:
    return {
        key: getattr(body, key)
        for key in ("url", "path", "library_type", "library_id", "collection_key")
        if getattr(body, key) is not None
    }


async def _submit(command_name: str, args: Dict[str, Any]) -> Optional[str]:
    from surreal_commands import submit_command

    import commands.living_commands  # noqa: F401  (registers the commands)

    command_id = await asyncio.to_thread(
        submit_command, "open_notebook", command_name, args
    )
    return str(command_id) if command_id else None


async def _notebook_for(principal: Any, notebook_id: str, needed: str) -> None:
    """The caller's role on the notebook, then that it exists."""
    await require_notebook_role(caller(principal), notebook_id, needed)
    await Notebook.get(notebook_id)


async def _watcher_for(principal: Any, watcher_id: str, needed: str) -> Dict[str, Any]:
    """The feed, once the caller has ``needed`` on its notebook."""
    principal = caller(principal)
    row = await watchers.get_watcher(watcher_id)
    notebook = row.get("notebook")
    if not notebook:
        if not (principal.sees_all_notebooks and principal.notebook_ids is None):
            raise NotFoundError("Feed not found")
        if needed != NB_VIEWER and not principal.can_write:
            raise PermissionDeniedError("This access key can only read.")
        return row
    try:
        await require_notebook_role(principal, str(notebook), needed)
    except NotFoundError:
        raise NotFoundError("Feed not found")
    return row


def _require_admin_for_folder(principal: Any) -> None:
    if not caller(principal).is_admin:
        raise PermissionDeniedError("Only an admin can watch a folder on the server.")


@router.get("/watchers/options", response_model=WatcherOptionsResponse)
async def watcher_options():
    """What this server allows: watchable base folders, where the scheduler runs."""
    dirs = allowed_watch_dirs()
    return WatcherOptionsResponse(
        folder_watching_enabled=bool(dirs),
        watch_dirs=[str(path) for path in dirs],
        scheduler=scheduler_mode(),
    )


@router.get("/notebooks/{notebook_id}/watchers", response_model=List[WatcherResponse])
async def list_notebook_watchers(
    notebook_id: str, principal: Principal = Depends(get_principal)
):
    await _notebook_for(principal, notebook_id, NB_VIEWER)
    rows = await watchers.list_watchers(notebook_id)
    return [await _watcher_response(row) for row in rows]


@router.post("/notebooks/{notebook_id}/watchers", response_model=WatcherResponse)
async def create_notebook_watcher(
    notebook_id: str,
    body: WatcherCreate,
    principal: Principal = Depends(get_principal),
):
    await _notebook_for(principal, notebook_id, NB_EDITOR)
    if body.kind == "folder":
        _require_admin_for_folder(principal)
    row = await watchers.create_watcher(
        notebook_id,
        body.kind,
        body.name,
        _config_from(body),
        interval_minutes=body.interval_minutes,
        max_items=body.max_items,
        api_key=body.api_key,
    )
    return await _watcher_response(row)


@router.put("/watchers/{watcher_id}", response_model=WatcherResponse)
async def update_watcher(
    watcher_id: str,
    body: WatcherUpdate,
    principal: Principal = Depends(get_principal),
):
    current = await _watcher_for(principal, watcher_id, NB_EDITOR)
    config = _config_from(body)
    if config and current.get("kind") == "folder":
        _require_admin_for_folder(principal)
    if config:
        # A partial edit keeps the settings that were not sent.
        config = {**(current.get("config") or {}), **config}
    row = await watchers.update_watcher(
        watcher_id,
        name=body.name,
        config=config or None,
        interval_minutes=body.interval_minutes,
        max_items=body.max_items,
        api_key=body.api_key,
    )
    return await _watcher_response(row)


@router.post("/watchers/{watcher_id}/pause", response_model=WatcherResponse)
async def pause_watcher(watcher_id: str, principal: Principal = Depends(get_principal)):
    await _watcher_for(principal, watcher_id, NB_EDITOR)
    return await _watcher_response(await watchers.set_watcher_paused(watcher_id, True))


@router.post("/watchers/{watcher_id}/resume", response_model=WatcherResponse)
async def resume_watcher(
    watcher_id: str, principal: Principal = Depends(get_principal)
):
    await _watcher_for(principal, watcher_id, NB_EDITOR)
    return await _watcher_response(await watchers.set_watcher_paused(watcher_id, False))


@router.post("/watchers/{watcher_id}/run", response_model=RunResponse)
async def run_watcher_now(
    watcher_id: str, principal: Principal = Depends(get_principal)
):
    watcher = await _watcher_for(principal, watcher_id, NB_EDITOR)
    command_id = await _submit(
        "run_watcher", {"watcher_id": str(watcher["id"]), "trigger": "manual"}
    )
    return RunResponse(command_id=command_id)


@router.delete("/watchers/{watcher_id}")
async def delete_watcher(
    watcher_id: str, principal: Principal = Depends(get_principal)
):
    await _watcher_for(principal, watcher_id, NB_EDITOR)
    await watchers.delete_watcher(watcher_id)
    return {"message": "Feed deleted"}


async def _briefing_response(
    notebook_id: str, row: Optional[Dict[str, Any]]
) -> BriefingResponse:
    data = {**briefings.DEFAULTS, **(row or {})}
    next_run = None
    if row:
        schedule = await schedule_store.get_schedule_for(str(row["id"]))
        if schedule and schedule.get("enabled"):
            next_run = schedule.get("next_run_at")
    return BriefingResponse(
        id=str(row["id"]) if row else None,
        notebook_id=notebook_id,
        enabled=bool(data["enabled"]),
        frequency=data["frequency"],
        time=data["time"],
        weekday=int(data["weekday"] or 0),
        timezone=data["timezone"],
        skip_when_empty=bool(data["skip_when_empty"]),
        make_podcast=bool(data["make_podcast"]),
        episode_profile=data.get("episode_profile"),
        last_briefing_at=_iso(data.get("last_briefing_at")),
        last_run_at=_iso(data.get("last_run_at")),
        last_status=data.get("last_status") or "never",
        last_error=data.get("last_error"),
        last_note_id=str(data["last_note"]) if data.get("last_note") else None,
        next_run_at=_iso(next_run),
    )


@router.get("/notebooks/{notebook_id}/briefing", response_model=BriefingResponse)
async def get_notebook_briefing(
    notebook_id: str, principal: Principal = Depends(get_principal)
):
    await _notebook_for(principal, notebook_id, NB_VIEWER)
    return await _briefing_response(
        notebook_id, await briefings.get_briefing(notebook_id)
    )


@router.put("/notebooks/{notebook_id}/briefing", response_model=BriefingResponse)
async def update_notebook_briefing(
    notebook_id: str,
    body: BriefingUpdate,
    principal: Principal = Depends(get_principal),
):
    await _notebook_for(principal, notebook_id, NB_EDITOR)
    row = await briefings.save_briefing(
        notebook_id, body.model_dump(exclude_unset=True)
    )
    return await _briefing_response(notebook_id, row)


@router.post("/notebooks/{notebook_id}/briefing/run", response_model=RunResponse)
async def run_notebook_briefing(
    notebook_id: str, principal: Principal = Depends(get_principal)
):
    """Write a briefing now, whatever the schedule says."""
    await _notebook_for(principal, notebook_id, NB_EDITOR)
    row = await briefings.get_briefing(notebook_id)
    if not row:
        row = await briefings.save_briefing(notebook_id, {})
    command_id = await _submit(
        "run_briefing", {"briefing_id": str(row["id"]), "trigger": "manual"}
    )
    return RunResponse(command_id=command_id)
