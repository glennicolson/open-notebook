"""Storage for custom agents, agent runs and approvals."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError

EXPORT_FORMAT = "open-notebook-agent"
EXPORT_VERSION = 1
MAX_STEPS_LIMIT = 20
AGENT_FIELDS = (
    "name",
    "description",
    "instructions",
    "model_id",
    "allowed_tools",
    "notebook_ids",
    "max_steps",
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _get_checked(prefix: str, record_id: str, label: str) -> Any:
    if not str(record_id).startswith(f"{prefix}:"):
        raise NotFoundError(f"{label} not found")
    return ensure_record_id(str(record_id))


async def _get(prefix: str, record_id: str, label: str) -> Dict[str, Any]:
    rows = await repo_query(
        "SELECT * FROM $id", {"id": _get_checked(prefix, record_id, label)}
    )
    if not rows:
        raise NotFoundError(f"{label} not found")
    return rows[0]


# --- custom agents -------------------------------------------------------------


def clean_agent(data: Dict[str, Any]) -> Dict[str, Any]:
    name = str(data.get("name") or "").strip()[:80]
    if not name:
        raise InvalidInputError("Give the agent a name")
    tools = [str(t)[:64] for t in data.get("allowed_tools") or []][:100]
    notebooks = [str(n) for n in data.get("notebook_ids") or []][:20]
    if any(not n.startswith("notebook:") for n in notebooks):
        raise InvalidInputError("Notebook ids look like notebook:<id>")
    try:
        steps = int(data.get("max_steps") or 8)
    except (TypeError, ValueError) as e:
        raise InvalidInputError("max_steps must be a number") from e
    return {
        "name": name,
        "description": (str(data.get("description") or "").strip()[:500] or None),
        "instructions": str(data.get("instructions") or "")[:20_000],
        "model_id": (str(data.get("model_id") or "").strip() or None),
        "allowed_tools": list(dict.fromkeys(tools)),
        "notebook_ids": list(dict.fromkeys(notebooks)),
        "max_steps": max(1, min(steps, MAX_STEPS_LIMIT)),
    }


async def list_agents() -> List[Dict[str, Any]]:
    return await repo_query("SELECT * FROM agent ORDER BY name ASC")


async def get_agent(agent_id: str) -> Dict[str, Any]:
    return await _get("agent", agent_id, "Agent")


async def create_agent(
    data: Dict[str, Any], created_by: Optional[str] = None
) -> Dict[str, Any]:
    values = clean_agent(data)
    rows = await repo_query(
        "CREATE agent CONTENT $values",
        {"values": {**values, "created_by": created_by}},
    )
    return rows[0]


async def update_agent(agent_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    current = await get_agent(agent_id)
    merged = {key: current.get(key) for key in AGENT_FIELDS}
    merged.update({k: v for k, v in data.items() if k in AGENT_FIELDS})
    values = clean_agent(merged)
    rows = await repo_query(
        "UPDATE $id MERGE $values RETURN AFTER",
        {"id": ensure_record_id(agent_id), "values": {**values, "updated": _now()}},
    )
    return rows[0]


async def delete_agent(agent_id: str) -> None:
    await get_agent(agent_id)
    await repo_query(
        "UPDATE agent_run SET agent = NONE WHERE agent = $id",
        {"id": ensure_record_id(agent_id)},
    )
    await repo_query("DELETE $id", {"id": ensure_record_id(agent_id)})


def export_agent(agent: Dict[str, Any]) -> Dict[str, Any]:
    """Shareable JSON. Notebook ids are left out: they mean nothing elsewhere."""
    return {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "agent": {
            "name": agent.get("name"),
            "description": agent.get("description"),
            "instructions": agent.get("instructions") or "",
            "model_id": agent.get("model_id"),
            "allowed_tools": list(agent.get("allowed_tools") or []),
            "max_steps": agent.get("max_steps") or 8,
        },
    }


async def import_agent(
    document: Dict[str, Any], created_by: Optional[str] = None
) -> Dict[str, Any]:
    if document.get("format") != EXPORT_FORMAT:
        raise InvalidInputError("This is not an exported Open Notebook agent")
    if int(document.get("version") or 0) > EXPORT_VERSION:
        raise InvalidInputError("This agent was exported by a newer version")
    data = dict(document.get("agent") or {})
    data.pop("notebook_ids", None)
    model_id = data.get("model_id")
    if model_id:
        rows = await repo_query(
            "SELECT id FROM $id", {"id": ensure_record_id(str(model_id))}
        )
        if not rows:
            data["model_id"] = None  # a model of another installation
    existing = {a["name"] for a in await list_agents()}
    name = str(data.get("name") or "Imported agent").strip()[:70]
    candidate, n = name, 2
    while candidate in existing:
        candidate, n = f"{name} ({n})", n + 1
    data["name"] = candidate
    return await create_agent(data, created_by=created_by)


# --- runs ---------------------------------------------------------------------------


async def create_run(
    notebook_id: Optional[str],
    agent_id: Optional[str],
    title: str = "",
    model_id: Optional[str] = None,
    created_by: Optional[str] = None,
) -> Dict[str, Any]:
    rows = await repo_query(
        "CREATE agent_run SET notebook = $notebook, agent = $agent, title = $title, "
        "status = 'idle', messages = [], events = [], model_id = $model_id, "
        "created_by = $created_by",
        {
            "notebook": ensure_record_id(notebook_id) if notebook_id else None,
            "agent": ensure_record_id(agent_id) if agent_id else None,
            "title": title[:200],
            "model_id": model_id,
            "created_by": created_by,
        },
    )
    return rows[0]


async def get_run(run_id: str) -> Dict[str, Any]:
    return await _get("agent_run", run_id, "Agent conversation")


async def list_runs(
    notebook_id: Optional[str], limit: int = 50
) -> List[Dict[str, Any]]:
    fields = (
        "id, title, status, notebook, agent, model_id, created_by, created, updated"
    )
    if notebook_id:
        return await repo_query(
            f"SELECT {fields} FROM agent_run WHERE notebook = $notebook "
            "ORDER BY updated DESC LIMIT $limit",
            {"notebook": ensure_record_id(notebook_id), "limit": limit},
        )
    return await repo_query(
        f"SELECT {fields} FROM agent_run ORDER BY updated DESC LIMIT $limit",
        {"limit": limit},
    )


async def save_run(run_id: str, **fields: Any) -> None:
    if not fields:
        return
    assignments = ", ".join(f"{name} = ${name}" for name in fields)
    await repo_query(
        f"UPDATE $id SET {assignments}, updated = $now",
        {**fields, "id": ensure_record_id(run_id), "now": _now()},
    )


async def delete_run(run_id: str) -> None:
    await get_run(run_id)
    await repo_query(
        "DELETE agent_approval WHERE run = $id", {"id": ensure_record_id(run_id)}
    )
    await repo_query("DELETE $id", {"id": ensure_record_id(run_id)})


# --- approvals -----------------------------------------------------------------------


async def create_approval(run_id: str, call: Dict[str, Any]) -> Dict[str, Any]:
    rows = await repo_query(
        "CREATE agent_approval SET run = $run, tool_call_id = $call_id, tool = $tool, "
        "risk = $risk, args = $args, summary = $summary, status = 'pending'",
        {
            "run": ensure_record_id(run_id),
            "call_id": call["id"],
            "tool": call["name"],
            "risk": call["risk"],
            "args": call.get("args") or {},
            "summary": call.get("summary") or "",
        },
    )
    return rows[0]


async def pending_approvals(run_id: str) -> List[Dict[str, Any]]:
    return await repo_query(
        "SELECT * FROM agent_approval WHERE run = $run AND status = 'pending' "
        "ORDER BY created ASC",
        {"run": ensure_record_id(run_id)},
    )


async def decide_approval(
    approval_id: str, approve: bool, decided_by: Optional[str] = None
) -> Dict[str, Any]:
    approval = await _get("agent_approval", approval_id, "Approval")
    if approval.get("status") != "pending":
        raise InvalidInputError("This action was already decided")
    rows = await repo_query(
        "UPDATE $id SET status = $status, decided_by = $by, decided_at = $now "
        "RETURN AFTER",
        {
            "id": ensure_record_id(approval_id),
            "status": "approved" if approve else "denied",
            "by": decided_by,
            "now": _now(),
        },
    )
    return rows[0]


async def expire_pending(run_id: str) -> None:
    await repo_query(
        "UPDATE agent_approval SET status = 'expired' WHERE run = $run "
        "AND status = 'pending'",
        {"run": ensure_record_id(run_id)},
    )
