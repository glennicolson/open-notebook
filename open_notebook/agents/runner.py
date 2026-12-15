"""The agent loop: a LangGraph tool-calling graph with approval pauses.

    START -> (unanswered tool calls? tools : model)
    model -> (tool calls? tools : END)
    tools -> (a call waits for approval? END : model)

The graph has no checkpointer: an agent conversation (``agent_run``) stores
its LangChain messages itself, and a turn starts from them. A tool call whose
permission level is ``ask`` is not run; an ``agent_approval`` row is created,
the run's status becomes ``awaiting_approval`` and the turn ends. When the
person decides, the next turn starts at ``tools`` with the decisions, runs
the approved calls, answers the denied ones with a refusal, and goes on.

The model sees only tools it may use: tools set to ``never``, unavailable on
this server, or outside a custom agent's allowed list are not offered. The
last step of a turn is run without tools, so a turn always ends in an answer.
"""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from ai_prompter import Prompter
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    messages_from_dict,
    messages_to_dict,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from loguru import logger
from typing_extensions import TypedDict

from open_notebook.agents import store
from open_notebook.agents.permissions import level_for, load_settings
from open_notebook.agents.tools import AgentTool, ToolContext, all_tools, cap
from open_notebook.agents.tools import unavailable_reason as tool_unavailable
from open_notebook.exceptions import (
    ConfigurationError,
    InvalidInputError,
    OpenNotebookError,
)
from open_notebook.utils import clean_thinking_content
from open_notebook.utils.error_classifier import classify_error
from open_notebook.utils.text_utils import extract_text_content

DEFAULT_MAX_STEPS = 8
TOOL_TIMEOUT_SECONDS = 120.0
MAX_EVENTS = 500
Emit = Callable[[Dict[str, Any]], Awaitable[None]]


async def _no_emit(event: Dict[str, Any]) -> None:
    return None


@dataclass
class AgentRuntime:
    tools: List[AgentTool]
    levels: Dict[str, str]
    system_prompt: str
    ctx: ToolContext
    model_id: Optional[str] = None
    max_steps: int = DEFAULT_MAX_STEPS
    emit: Emit = _no_emit
    # Tests pass a chat model; normally it is provisioned per call.
    model: Any = None
    events: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def by_name(self) -> Dict[str, AgentTool]:
        return {tool.name: tool for tool in self.tools}

    async def record(self, event: Dict[str, Any]) -> None:
        event = {"at": datetime.now(timezone.utc).isoformat(), **event}
        self.events.append(event)
        await self.emit(event)


class AgentState(TypedDict, total=False):
    messages: List[BaseMessage]
    decisions: Dict[str, bool]
    pending: List[Dict[str, Any]]
    steps: int


def _runtime(config: RunnableConfig) -> AgentRuntime:
    return config["configurable"]["runtime"]


def _unanswered(messages: List[BaseMessage]) -> List[Dict[str, Any]]:
    """Tool calls of the last AI message that have no ToolMessage yet."""
    last_ai_index = None
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], AIMessage):
            last_ai_index = index
            break
    if last_ai_index is None:
        return []
    ai = messages[last_ai_index]
    answered = {
        m.tool_call_id
        for m in messages[last_ai_index + 1 :]
        if isinstance(m, ToolMessage)
    }
    return [
        call
        for call in getattr(ai, "tool_calls", []) or []
        if call["id"] not in answered
    ]


async def _model(runtime: AgentRuntime, final: bool, payload: List[BaseMessage]) -> Any:
    from open_notebook.ai.provision import provision_langchain_model

    model = runtime.model
    if model is None:
        model = await provision_langchain_model(
            str(payload),
            runtime.model_id,
            "tools",
            max_tokens=4096,
            feature="agent",
            notebook_id=runtime.ctx.notebook_id,
        )
    if final or not runtime.tools:
        return model
    try:
        return model.bind_tools([tool.openai_spec() for tool in runtime.tools])
    except NotImplementedError as e:
        raise ConfigurationError(
            "The selected model cannot call tools. Choose another model for agent "
            "mode (Settings, Tools, or the agent's own model)."
        ) from e


async def model_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    runtime = _runtime(config)
    steps = int(state.get("steps") or 0) + 1
    final = steps >= runtime.max_steps
    payload: List[BaseMessage] = [SystemMessage(content=runtime.system_prompt)]
    payload += list(state.get("messages") or [])
    if final and runtime.tools:
        payload.append(
            SystemMessage(
                content="Step limit reached: answer now with what you have, "
                "without calling tools."
            )
        )
    try:
        model = await _model(runtime, final, payload)
        ai = await model.ainvoke(payload)
    except OpenNotebookError:
        raise
    except Exception as e:
        exc_class, error_message = classify_error(e)
        raise exc_class(error_message) from e
    content = clean_thinking_content(extract_text_content(ai.content))
    calls = list(getattr(ai, "tool_calls", None) or []) if not final else []
    message = AIMessage(content=content, tool_calls=calls, id=getattr(ai, "id", None))
    if content.strip():
        await runtime.record({"type": "assistant", "content": content})
    if not calls and not content.strip():
        message = AIMessage(content="(The model returned an empty answer.)")
        await runtime.record({"type": "assistant", "content": message.content})
    return {"messages": list(state.get("messages") or []) + [message], "steps": steps}


async def _execute(
    runtime: AgentRuntime, tool: AgentTool, call: Dict[str, Any]
) -> ToolMessage:
    await runtime.record(
        {
            "type": "tool_call",
            "id": call["id"],
            "tool": tool.name,
            "label": tool.label,
            "args": call.get("args") or {},
        }
    )
    try:
        args = tool.validate(call.get("args") or {})
        result = await asyncio.wait_for(
            tool.run(runtime.ctx, args), timeout=TOOL_TIMEOUT_SECONDS
        )
        text = result if isinstance(result, str) else json.dumps(result, default=str)
        text = cap(text)
        await runtime.record(
            {
                "type": "tool_result",
                "id": call["id"],
                "tool": tool.name,
                "ok": True,
                "output": text[:2000],
            }
        )
        return ToolMessage(content=text, tool_call_id=call["id"], name=tool.name)
    except asyncio.TimeoutError:
        error = f"{tool.label} did not finish in {int(TOOL_TIMEOUT_SECONDS)} seconds"
    except OpenNotebookError as e:
        error = str(e)
    except Exception as e:
        logger.warning(f"Agent tool {tool.name} failed: {e}")
        error = f"{type(e).__name__}: {e}"
    await runtime.record(
        {
            "type": "tool_result",
            "id": call["id"],
            "tool": tool.name,
            "ok": False,
            "error": error[:500],
        }
    )
    return ToolMessage(
        content=f"The tool failed: {error[:1000]}",
        tool_call_id=call["id"],
        name=tool.name,
        status="error",
    )


async def tools_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    runtime = _runtime(config)
    messages = list(state.get("messages") or [])
    decisions = dict(state.get("decisions") or {})
    pending: List[Dict[str, Any]] = []
    tools = runtime.by_name
    for call in _unanswered(messages):
        tool = tools.get(call["name"])
        if tool is None:
            # Known but not offered: set to "never", unavailable here, or
            # outside this agent's allowed tools.
            reason = (
                "This tool is not allowed by the person's settings."
                if call["name"] in runtime.levels
                else f"There is no tool named {call['name']}."
            )
            messages.append(
                ToolMessage(
                    content=reason,
                    tool_call_id=call["id"],
                    status="error",
                )
            )
            continue
        level = runtime.levels.get(tool.name, "ask")
        decision = decisions.get(call["id"])
        if level == "never" or decision is False:
            reason = (
                "The person declined this action."
                if decision is False
                else "This tool is not allowed by the person's settings."
            )
            await runtime.record(
                {
                    "type": "tool_result",
                    "id": call["id"],
                    "tool": tool.name,
                    "ok": False,
                    "denied": True,
                    "error": reason,
                }
            )
            messages.append(
                ToolMessage(
                    content=reason,
                    tool_call_id=call["id"],
                    name=tool.name,
                    status="error",
                )
            )
            continue
        if level == "ask" and decision is not True:
            args = call.get("args") or {}
            pending.append(
                {
                    "id": call["id"],
                    "name": tool.name,
                    "label": tool.label,
                    "risk": tool.risk,
                    "args": args,
                    "summary": tool.describe_call(args),
                }
            )
            continue
        messages.append(await _execute(runtime, tool, call))
    for attachment in runtime.ctx.attachments:
        await runtime.record({"type": "attachment", **attachment})
    runtime.ctx.attachments.clear()
    return {"messages": messages, "pending": pending}


def _after_model(state: AgentState) -> str:
    return "tools" if _unanswered(list(state.get("messages") or [])) else END


def _after_tools(state: AgentState) -> str:
    return END if state.get("pending") else "model"


def _start(state: AgentState) -> str:
    return "tools" if _unanswered(list(state.get("messages") or [])) else "model"


_builder = StateGraph(AgentState)
_builder.add_node("model", model_node)
_builder.add_node("tools", tools_node)
_builder.add_conditional_edges(START, _start, {"tools": "tools", "model": "model"})
_builder.add_conditional_edges("model", _after_model, {"tools": "tools", END: END})
_builder.add_conditional_edges("tools", _after_tools, {"model": "model", END: END})
graph = _builder.compile()


# --- building a runtime for a run -------------------------------------------------


async def _notebooks(ids: List[str]) -> List[Dict[str, Any]]:
    from open_notebook.domain.notebook import Notebook

    found = []
    for notebook_id in ids:
        try:
            notebook = await Notebook.get(notebook_id)
            found.append(
                {
                    "id": str(notebook.id),
                    "name": notebook.name,
                    "description": (notebook.description or "")[:300],
                }
            )
        except Exception:
            continue
    return found


async def available_tools(
    allowed: Optional[List[str]] = None,
) -> tuple[List[AgentTool], Dict[str, str]]:
    """Tools the model may be offered, and every tool's level."""
    settings = await load_settings()
    levels: Dict[str, str] = {}
    offered: List[AgentTool] = []
    for tool in await all_tools():
        level = level_for(tool.name, tool.risk, settings.permissions)
        levels[tool.name] = level
        if level == "never" or (allowed and tool.name not in allowed):
            continue
        if await tool_unavailable(tool):
            continue
        offered.append(tool)
    return offered, levels


async def build_runtime(
    run: Dict[str, Any], emit: Emit = _no_emit, model: Any = None
) -> AgentRuntime:
    agent = None
    if run.get("agent"):
        try:
            agent = await store.get_agent(str(run["agent"]))
        except Exception:
            agent = None
    notebook_ids = list((agent or {}).get("notebook_ids") or [])
    if run.get("notebook"):
        notebook_id = str(run["notebook"])
        if notebook_ids and notebook_id not in notebook_ids:
            raise InvalidInputError("This agent is limited to other notebooks")
        notebook_ids = [notebook_id] + [n for n in notebook_ids if n != notebook_id]
    tools, levels = await available_tools(
        list((agent or {}).get("allowed_tools") or [])
    )
    settings = await load_settings()
    system_prompt = Prompter(prompt_template="agents/system").render(
        data={
            "today": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "notebooks": await _notebooks(notebook_ids),
            "instructions": (agent or {}).get("instructions") or "",
            "tools": [
                {"name": t.name, "description": t.description, "level": levels[t.name]}
                for t in tools
            ],
        }
    )
    return AgentRuntime(
        tools=tools,
        levels=levels,
        system_prompt=system_prompt,
        ctx=ToolContext(
            notebook_ids=notebook_ids,
            run_id=str(run["id"]),
            created_by=run.get("created_by"),
        ),
        model_id=run.get("model_id")
        or (agent or {}).get("model_id")
        or settings.default_model_id,
        max_steps=int((agent or {}).get("max_steps") or DEFAULT_MAX_STEPS),
        emit=emit,
        model=model,
    )


# --- one turn -----------------------------------------------------------------------


_locks: Dict[str, asyncio.Lock] = {}


def run_lock(run_id: str) -> asyncio.Lock:
    return _locks.setdefault(run_id, asyncio.Lock())


async def run_turn(
    run_id: str,
    *,
    user_text: Optional[str] = None,
    decisions: Optional[Dict[str, bool]] = None,
    emit: Emit = _no_emit,
    model: Any = None,
) -> Dict[str, Any]:
    """Run one turn: a new message, or the decisions on pending approvals.

    Returns ``{"status", "approvals"}``; every step was also passed to
    ``emit`` and stored on the run.
    """
    lock = run_lock(run_id)
    if lock.locked():
        raise InvalidInputError("The agent is still working on this conversation")
    async with lock:
        run = await store.get_run(run_id)
        messages = messages_from_dict(list(run.get("messages") or []))
        pending_rows = await store.pending_approvals(run_id)
        if user_text is not None:
            text = user_text.strip()
            if not text:
                raise InvalidInputError("Write a message first")
            if pending_rows or _unanswered(messages):
                raise InvalidInputError(
                    "Approve or decline the pending actions before sending a new message"
                )
            messages.append(HumanMessage(content=text[:20_000]))
        elif not pending_rows and not _unanswered(messages):
            raise InvalidInputError("Nothing is waiting for a decision")
        runtime = await build_runtime(run, emit=emit, model=model)
        if user_text is not None:
            await runtime.record(
                {"type": "user", "content": user_text.strip()[:20_000]}
            )
            if not run.get("title"):
                await store.save_run(run_id, title=user_text.strip()[:80])
        chosen = dict(decisions or {})
        for row in pending_rows:
            call_id = str(row["tool_call_id"])
            if call_id in chosen:
                await store.decide_approval(
                    str(row["id"]), chosen[call_id], run.get("created_by")
                )
                await runtime.record(
                    {
                        "type": "approval_decided",
                        "id": call_id,
                        "tool": row["tool"],
                        "approved": chosen[call_id],
                    }
                )
        await store.save_run(run_id, status="running", error=None)
        approvals: List[Dict[str, Any]] = []
        status = "idle"
        error: Optional[str] = None
        try:
            state: AgentState = {
                "messages": messages,
                "decisions": chosen,
                "pending": [],
                "steps": 0,
            }
            result: Any = await graph.ainvoke(  # type: ignore[call-overload]
                state,
                config={"configurable": {"runtime": runtime}, "recursion_limit": 100},
            )
            messages = list(result.get("messages") or messages)
            for call in result.get("pending") or []:
                row = await store.create_approval(run_id, call)
                approval = {**call, "approval_id": str(row["id"])}
                approvals.append(approval)
                await runtime.record({"type": "approval_required", **approval})
            status = "awaiting_approval" if approvals else "idle"
        except OpenNotebookError as e:
            status, error = "error", str(e)
            await runtime.record({"type": "error", "message": error})
        except Exception as e:
            logger.exception(e)
            status, error = "error", "The agent stopped because of an unexpected error"
            await runtime.record({"type": "error", "message": error})
        events = list(run.get("events") or []) + runtime.events
        await store.save_run(
            run_id,
            messages=messages_to_dict(messages),
            events=events[-MAX_EVENTS:],
            status=status,
            error=error,
        )
        await runtime.record({"type": "done", "status": status})
        return {"status": status, "approvals": approvals, "error": error}
