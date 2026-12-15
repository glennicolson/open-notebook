"""Agent mode: tools, permissions, custom agents, conversations, flows, plugins."""

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from loguru import logger
from pydantic import BaseModel, Field

from api.library_access import (
    LibrarySharing,
    can_delete,
    can_edit,
    creator,
    mark_created,
    user_names,
)
from api.library_access import (
    can_read as can_read_item,
)
from api.library_access import (
    sharing_for as item_sharing,
)
from api.permissions import (
    NB_VIEWER,
    Principal,
    acting_user_id,
    caller,
    can_see_chat_session,
    get_principal,
    require_admin,
    require_notebook_role,
    require_notebooks_role,
)
from api.routers._sse import sse, sse_keepalive, stream_headers
from open_notebook.agents import flows, store
from open_notebook.agents.permissions import (
    LEVELS,
    AgentSettings,
    level_for,
    load_settings,
)
from open_notebook.agents.plugins import load_plugins
from open_notebook.agents.runner import run_turn
from open_notebook.agents.tools import all_tools, unavailable_reason
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    OpenNotebookError,
    PermissionDeniedError,
)

router = APIRouter()

KEEPALIVE_SECONDS = 15.0


# --- who sees what (ADR-029) ----------------------------------------------------
#
# Custom agents and flows belong to their author. Those made without an
# account (the configured admin login, or before accounts) are the
# instance's and everyone may use them; admins see and change all of them.
# An agent's author may also publish it to the instance (ADR-044): then
# everyone may use or copy it, and only the author changes it.
# Conversations (and their approvals) are personal, like chats.


def _author(row: Dict[str, Any]) -> Optional[str]:
    return str(row["created_by"]) if row.get("created_by") else None


def _visible(principal: Principal, row: Dict[str, Any]) -> bool:
    principal = caller(principal)
    owner = _author(row)
    return owner is None or owner == principal.user_id or principal.is_admin


def _require_author(principal: Principal, row: Dict[str, Any], what: str) -> None:
    principal = caller(principal)
    if not _visible(principal, row):
        raise NotFoundError(f"{what} not found")
    if not principal.is_admin and _author(row) != principal.user_id:
        raise PermissionDeniedError(
            f"Only the author of this {what.lower()} can change it."
        )


async def _visible_agent(principal: Principal, agent_id: str) -> Dict[str, Any]:
    agent = await store.get_agent(agent_id)
    if not can_read_item(caller(principal), agent):
        raise NotFoundError("Agent not found")
    return agent


def _require_agent_change(
    principal: Principal, agent: Dict[str, Any], deleting: bool = False
) -> None:
    principal = caller(principal)
    if not can_read_item(principal, agent):
        raise NotFoundError("Agent not found")
    allowed = can_delete(principal, agent) if deleting else can_edit(principal, agent)
    if not allowed:
        raise PermissionDeniedError("Only the author of this agent can change it.")


async def _visible_flow(principal: Principal, flow_id: str) -> Dict[str, Any]:
    flow = await flows.get_flow(flow_id)
    if not _visible(principal, flow):
        raise NotFoundError("Flow not found")
    return flow


async def _own_run(principal: Principal, run_id: str) -> Dict[str, Any]:
    run = await store.get_run(run_id)
    if not can_see_chat_session(principal, _author(run)):
        raise NotFoundError("Agent conversation not found")
    if run.get("notebook"):
        await require_notebook_role(principal, str(run["notebook"]), NB_VIEWER)
    return run


async def _check_agent_notebooks(principal: Principal, body: "AgentBody") -> None:
    if body.notebook_ids:
        await require_notebooks_role(principal, body.notebook_ids, NB_VIEWER)


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if isinstance(value, datetime) else str(value)


# --- tools and settings ----------------------------------------------------------


class ToolInfo(BaseModel):
    name: str
    label: str
    description: str
    risk: str
    group: str
    level: Literal["always", "ask", "never"]
    available: bool
    unavailable_reason: Optional[str] = None
    parameters: Dict[str, Any] = {}


@router.get("/agents/tools", response_model=List[ToolInfo])
async def list_tools():
    """Every tool with its permission level and whether it can run here."""
    settings = await load_settings()
    result = []
    for tool in await all_tools():
        reason = await unavailable_reason(tool)
        result.append(
            ToolInfo(
                name=tool.name,
                label=tool.label,
                description=tool.description,
                risk=tool.risk,
                group=tool.group,
                level=level_for(tool.name, tool.risk, settings.permissions),  # type: ignore[arg-type]
                available=reason is None,
                unavailable_reason=reason,
                parameters=tool.parameters(),
            )
        )
    return result


class AgentSettingsResponse(BaseModel):
    permissions: Dict[str, str] = {}
    browse_enabled: bool = False
    browse_installed: bool = False
    default_model_id: Optional[str] = None


class AgentSettingsUpdate(BaseModel):
    permissions: Optional[Dict[str, Literal["always", "ask", "never"]]] = None
    browse_enabled: Optional[bool] = None
    default_model_id: Optional[str] = None


def _settings_response(settings: AgentSettings) -> AgentSettingsResponse:
    from open_notebook.agents.browse import playwright_available

    return AgentSettingsResponse(
        permissions=dict(settings.permissions or {}),
        browse_enabled=bool(settings.browse_enabled),
        browse_installed=playwright_available(),
        default_model_id=settings.default_model_id,
    )


@router.get("/agents/settings", response_model=AgentSettingsResponse)
async def get_agent_settings():
    return _settings_response(await load_settings())


@router.put(
    "/agents/settings",
    response_model=AgentSettingsResponse,
    dependencies=[Depends(require_admin)],
)
async def update_agent_settings(body: AgentSettingsUpdate):
    settings = await load_settings()
    if body.permissions is not None:
        known = {tool.name for tool in await all_tools()}
        cleaned: Dict[str, str] = {
            k: str(v) for k, v in body.permissions.items() if v in LEVELS
        }
        unknown = [k for k in cleaned if k not in known]
        if unknown:
            raise InvalidInputError(f"Unknown tool: {', '.join(unknown[:5])}")
        settings.permissions = cleaned
    if body.browse_enabled is not None:
        settings.browse_enabled = body.browse_enabled
    if "default_model_id" in body.model_fields_set:
        settings.default_model_id = body.default_model_id or None
    await settings.update()
    return _settings_response(settings)


class PluginInfo(BaseModel):
    name: str
    origin: str
    tools: List[str] = []
    error: Optional[str] = None


@router.get(
    "/agents/plugins",
    response_model=List[PluginInfo],
    dependencies=[Depends(require_admin)],
)
async def list_plugins():
    """Plugins the operator listed in OPEN_NOTEBOOK_PLUGINS, and how they loaded."""
    return [
        PluginInfo(name=p.name, origin=p.origin, tools=p.tools, error=p.error)
        for p in load_plugins()
    ]


# --- custom agents -------------------------------------------------------------------


class AgentBody(BaseModel):
    name: Optional[str] = Field(None, max_length=80)
    description: Optional[str] = Field(None, max_length=500)
    instructions: Optional[str] = Field(None, max_length=20_000)
    model_id: Optional[str] = None
    allowed_tools: Optional[List[str]] = None
    notebook_ids: Optional[List[str]] = None
    max_steps: Optional[int] = Field(None, ge=1, le=20)
    visibility: Optional[Literal["private", "instance"]] = Field(
        None, description="New agents only: private (default) or the instance"
    )


class AgentResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    instructions: str = ""
    model_id: Optional[str] = None
    allowed_tools: List[str] = []
    notebook_ids: List[str] = []
    max_steps: int = 8
    created: Optional[str] = None
    updated: Optional[str] = None
    sharing: Optional[LibrarySharing] = None


def _agent_response(
    row: Dict[str, Any], sharing: Optional[LibrarySharing] = None
) -> AgentResponse:
    return AgentResponse(
        id=str(row["id"]),
        name=row["name"],
        description=row.get("description"),
        instructions=row.get("instructions") or "",
        model_id=str(row["model_id"]) if row.get("model_id") else None,
        allowed_tools=list(row.get("allowed_tools") or []),
        notebook_ids=[str(n) for n in row.get("notebook_ids") or []],
        max_steps=int(row.get("max_steps") or 8),
        created=_iso(row.get("created")),
        updated=_iso(row.get("updated")),
        sharing=sharing,
    )


async def _with_sharing(
    principal: Principal, rows: List[Dict[str, Any]]
) -> List[AgentResponse]:
    principal = caller(principal)
    names = await user_names(str(r.get("created_by") or "") for r in rows)
    return [
        _agent_response(r, item_sharing(principal, r, names))
        for r in rows
        if can_read_item(principal, r)
    ]


async def _fresh(principal: Principal, agent_id: str) -> AgentResponse:
    return (await _with_sharing(principal, [await store.get_agent(agent_id)]))[0]


@router.get("/agents", response_model=List[AgentResponse])
async def list_agents(principal: Principal = Depends(get_principal)):
    """The caller's own agents and those shared with the instance."""
    return await _with_sharing(principal, await store.list_agents())


@router.post("/agents", response_model=AgentResponse)
async def create_agent(body: AgentBody, principal: Principal = Depends(creator)):
    await _check_agent_notebooks(principal, body)
    data = body.model_dump(exclude_none=True)
    visibility = data.pop("visibility", None)
    row = await store.create_agent(data, created_by=acting_user_id(principal))
    await mark_created(str(row["id"]), caller(principal), visibility)
    return await _fresh(principal, str(row["id"]))


@router.post("/agents/import", response_model=AgentResponse)
async def import_agent(
    document: Dict[str, Any], principal: Principal = Depends(creator)
):
    """Import an agent exported as JSON (notebook scope is not carried over)."""
    row = await store.import_agent(document, created_by=acting_user_id(principal))
    await mark_created(str(row["id"]), caller(principal))
    return await _fresh(principal, str(row["id"]))


# --- conversations -------------------------------------------------------------------


class RunCreate(BaseModel):
    notebook_id: Optional[str] = None
    agent_id: Optional[str] = None
    model_id: Optional[str] = None
    title: str = Field("", max_length=200)


class ApprovalInfo(BaseModel):
    approval_id: str
    tool_call_id: str
    tool: str
    risk: str
    args: Dict[str, Any] = {}
    summary: str = ""


class RunResponse(BaseModel):
    id: str
    title: str = ""
    status: str
    notebook_id: Optional[str] = None
    agent_id: Optional[str] = None
    model_id: Optional[str] = None
    error: Optional[str] = None
    events: Optional[List[Dict[str, Any]]] = None
    approvals: List[ApprovalInfo] = []
    created: Optional[str] = None
    updated: Optional[str] = None


async def _run_response(row: Dict[str, Any], full: bool) -> RunResponse:
    approvals = []
    if full:
        approvals = [
            ApprovalInfo(
                approval_id=str(a["id"]),
                tool_call_id=str(a["tool_call_id"]),
                tool=a["tool"],
                risk=a.get("risk") or "external",
                args=dict(a.get("args") or {}),
                summary=a.get("summary") or "",
            )
            for a in await store.pending_approvals(str(row["id"]))
        ]
    return RunResponse(
        id=str(row["id"]),
        title=row.get("title") or "",
        status=row.get("status") or "idle",
        notebook_id=str(row["notebook"]) if row.get("notebook") else None,
        agent_id=str(row["agent"]) if row.get("agent") else None,
        model_id=str(row["model_id"]) if row.get("model_id") else None,
        error=row.get("error"),
        events=list(row.get("events") or []) if full else None,
        approvals=approvals,
        created=_iso(row.get("created")),
        updated=_iso(row.get("updated")),
    )


@router.get("/agents/runs", response_model=List[RunResponse])
async def list_runs(
    notebook_id: Optional[str] = None, principal: Principal = Depends(get_principal)
):
    if notebook_id:
        await require_notebook_role(principal, notebook_id, NB_VIEWER)
    return [
        await _run_response(r, False)
        for r in await store.list_runs(notebook_id)
        if can_see_chat_session(principal, _author(r))
    ]


@router.post("/agents/runs", response_model=RunResponse)
async def create_run(body: RunCreate, principal: Principal = Depends(get_principal)):
    if body.notebook_id:
        from open_notebook.domain.notebook import Notebook

        await require_notebook_role(principal, body.notebook_id, NB_VIEWER)
        await Notebook.get(body.notebook_id)
    if body.agent_id:
        agent = await _visible_agent(principal, body.agent_id)
        scope = [str(n) for n in agent.get("notebook_ids") or []]
        if body.notebook_id and scope and body.notebook_id not in scope:
            raise InvalidInputError("This agent is limited to other notebooks")
    row = await store.create_run(
        body.notebook_id,
        body.agent_id,
        title=body.title,
        model_id=body.model_id,
        created_by=acting_user_id(principal),
    )
    return await _run_response(row, True)


@router.get("/agents/runs/{run_id}", response_model=RunResponse)
async def get_run(run_id: str, principal: Principal = Depends(get_principal)):
    return await _run_response(await _own_run(principal, run_id), True)


@router.delete("/agents/runs/{run_id}")
async def delete_run(run_id: str, principal: Principal = Depends(get_principal)):
    await _own_run(principal, run_id)
    await store.delete_run(run_id)
    return {"message": "Conversation deleted"}


class TurnRequest(BaseModel):
    """Either a new message, or decisions on the pending approvals."""

    message: Optional[str] = Field(None, max_length=20_000)
    decisions: Optional[Dict[str, bool]] = Field(
        None, description="tool_call_id -> approve (true) or decline (false)"
    )


class TurnResponse(BaseModel):
    status: str
    approvals: List[Dict[str, Any]] = []
    error: Optional[str] = None


def _turn_args(body: TurnRequest) -> Dict[str, Any]:
    if body.message is None and not body.decisions:
        raise InvalidInputError("Send a message or decisions")
    if body.message is not None and body.decisions:
        raise InvalidInputError("Send a message or decisions, not both")
    return {"user_text": body.message, "decisions": body.decisions}


@router.post("/agents/runs/{run_id}/turn", response_model=TurnResponse)
async def run_agent_turn(
    run_id: str, body: TurnRequest, principal: Principal = Depends(get_principal)
):
    """Run one turn and answer when it ends (no streaming)."""
    await _own_run(principal, run_id)
    return TurnResponse(**await run_turn(run_id, **_turn_args(body)))


@router.post("/agents/runs/{run_id}/stream")
async def stream_agent_turn(
    run_id: str, body: TurnRequest, principal: Principal = Depends(get_principal)
):
    """Run one turn and stream its steps as server-sent events.

    The turn goes on if the client disconnects: every step is also stored on
    the conversation, so reopening it shows what happened. Its tools act as
    the caller (the task keeps the request's context).
    """
    await _own_run(principal, run_id)
    args = _turn_args(body)
    queue: "asyncio.Queue[Optional[Dict[str, Any]]]" = asyncio.Queue()

    async def emit(event: Dict[str, Any]) -> None:
        await queue.put(event)

    async def work() -> None:
        try:
            await run_turn(run_id, emit=emit, **args)
        except OpenNotebookError as e:
            await queue.put({"type": "error", "message": str(e)})
        except Exception as e:
            logger.exception(e)
            await queue.put({"type": "error", "message": "The agent stopped"})
        finally:
            await queue.put(None)

    task = asyncio.create_task(work())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)

    async def events():
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)
            except asyncio.TimeoutError:
                yield sse_keepalive()
                continue
            if item is None:
                break
            yield sse(item)

    return StreamingResponse(
        events(), media_type="text/event-stream", headers=stream_headers()
    )


_tasks: set = set()


# --- flows ------------------------------------------------------------------------------


class FlowStep(BaseModel):
    type: Literal["prompt", "tool"]
    label: Optional[str] = Field(None, max_length=80)
    prompt: Optional[str] = Field(None, max_length=20_000)
    tool: Optional[str] = None
    args: Optional[Dict[str, Any]] = None


class FlowBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    description: Optional[str] = Field(None, max_length=500)
    steps: List[FlowStep] = Field(..., min_length=1, max_length=flows.MAX_STEPS)
    model_id: Optional[str] = None


class FlowResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    steps: List[Dict[str, Any]] = []
    model_id: Optional[str] = None
    created: Optional[str] = None
    updated: Optional[str] = None


def _flow_response(row: Dict[str, Any]) -> FlowResponse:
    return FlowResponse(
        id=str(row["id"]),
        name=row["name"],
        description=row.get("description"),
        steps=list(row.get("steps") or []),
        model_id=str(row["model_id"]) if row.get("model_id") else None,
        created=_iso(row.get("created")),
        updated=_iso(row.get("updated")),
    )


@router.get("/agents/flows", response_model=List[FlowResponse])
async def list_flows(principal: Principal = Depends(get_principal)):
    return [
        _flow_response(r) for r in await flows.list_flows() if _visible(principal, r)
    ]


@router.post("/agents/flows", response_model=FlowResponse)
async def create_flow(body: FlowBody, principal: Principal = Depends(get_principal)):
    row = await flows.save_flow(body.model_dump(), created_by=acting_user_id(principal))
    return _flow_response(row)


@router.get("/agents/flows/{flow_id}", response_model=FlowResponse)
async def get_flow(flow_id: str, principal: Principal = Depends(get_principal)):
    return _flow_response(await _visible_flow(principal, flow_id))


@router.put("/agents/flows/{flow_id}", response_model=FlowResponse)
async def update_flow(
    flow_id: str, body: FlowBody, principal: Principal = Depends(get_principal)
):
    _require_author(principal, await flows.get_flow(flow_id), "Flow")
    return _flow_response(await flows.save_flow(body.model_dump(), flow_id=flow_id))


@router.delete("/agents/flows/{flow_id}")
async def delete_flow(flow_id: str, principal: Principal = Depends(get_principal)):
    _require_author(principal, await flows.get_flow(flow_id), "Flow")
    await flows.delete_flow(flow_id)
    return {"message": "Flow deleted"}


class FlowRunRequest(BaseModel):
    input: str = Field("", max_length=20_000)
    notebook_id: Optional[str] = None
    approved_steps: List[int] = []
    save_note: bool = False


class FlowRunResponse(BaseModel):
    status: Literal["needs_approval", "completed", "error"]
    approvals: List[Dict[str, Any]] = []
    outputs: List[Dict[str, Any]] = []
    attachments: List[Dict[str, Any]] = []
    note_id: Optional[str] = None


@router.post("/agents/flows/{flow_id}/run", response_model=FlowRunResponse)
async def run_flow(
    flow_id: str, body: FlowRunRequest, principal: Principal = Depends(get_principal)
):
    """Run a flow. Steps whose tool is set to 'ask' must be in approved_steps."""
    flow = await _visible_flow(principal, flow_id)
    if body.notebook_id:
        from open_notebook.domain.notebook import Notebook

        await require_notebook_role(principal, body.notebook_id, NB_VIEWER)
        await Notebook.get(body.notebook_id)
    result = await flows.run_flow(
        flow,
        body.input,
        notebook_id=body.notebook_id,
        approved_steps=set(body.approved_steps),
        save_note=body.save_note,
    )
    return FlowRunResponse(**result)


# --- one agent (after the fixed paths above) ---------------------------------------


@router.get("/agents/{agent_id}", response_model=AgentResponse)
async def get_agent(agent_id: str, principal: Principal = Depends(get_principal)):
    agent = await _visible_agent(principal, agent_id)
    return await _fresh(principal, str(agent["id"]))


@router.put("/agents/{agent_id}", response_model=AgentResponse)
async def update_agent(
    agent_id: str, body: AgentBody, principal: Principal = Depends(get_principal)
):
    _require_agent_change(principal, await store.get_agent(agent_id))
    await _check_agent_notebooks(principal, body)
    row = await store.update_agent(agent_id, body.model_dump(exclude_unset=True))
    return await _fresh(principal, str(row["id"]))


@router.delete("/agents/{agent_id}")
async def delete_agent(agent_id: str, principal: Principal = Depends(get_principal)):
    _require_agent_change(principal, await store.get_agent(agent_id), deleting=True)
    await store.delete_agent(agent_id)
    return {"message": "Agent deleted"}


@router.get("/agents/{agent_id}/export")
async def export_agent(
    agent_id: str, principal: Principal = Depends(get_principal)
) -> Dict[str, Any]:
    """The agent as shareable JSON (without notebook ids)."""
    return store.export_agent(await _visible_agent(principal, agent_id))
