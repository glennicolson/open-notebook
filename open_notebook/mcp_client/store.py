"""The ``mcp_server`` table: add, edit, list tools, enable tools."""

import re
from typing import Any, Dict, List, Optional

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain import service_secret
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.mcp_client import client

MAX_SERVERS = 30
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slug(name: str) -> str:
    return _SLUG_RE.sub("_", (name or "").lower()).strip("_")[:24] or "server"


async def list_servers() -> List[Dict[str, Any]]:
    return await repo_query("SELECT * FROM mcp_server ORDER BY created ASC")


async def get_server(server_id: str) -> Dict[str, Any]:
    if not str(server_id).startswith("mcp_server:"):
        raise NotFoundError("MCP server not found")
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(server_id)})
    if not rows:
        raise NotFoundError("MCP server not found")
    return rows[0]


async def _validate(
    transport: str, command: Optional[str], args: List[str], url: Optional[str]
) -> Dict[str, Any]:
    if transport == "stdio":
        client.check_stdio(command or "", args)
        return {"command": (command or "").strip(), "args": args, "url": None}
    if transport in ("http", "sse"):
        return {"command": None, "args": [], "url": await client.check_url(url or "")}
    raise InvalidInputError("Transport must be 'stdio', 'http' or 'sse'")


async def create_server(
    name: str,
    transport: str,
    command: Optional[str] = None,
    args: Optional[List[str]] = None,
    url: Optional[str] = None,
    secrets: Optional[Dict[str, str]] = None,
    created_by: Optional[str] = None,
) -> Dict[str, Any]:
    name = (name or "").strip()[:60]
    if not name:
        raise InvalidInputError("Give the server a name")
    servers = await list_servers()
    if len(servers) >= MAX_SERVERS:
        raise InvalidInputError(f"At most {MAX_SERVERS} MCP servers")
    if any(slug(s["name"]) == slug(name) for s in servers):
        raise InvalidInputError(f"A server named '{name}' already exists")
    fields = await _validate(transport, command, list(args or []), url)
    names = [client.check_secret_name(n, transport) for n in (secrets or {})]
    rows = await repo_query(
        "CREATE mcp_server SET name = $name, transport = $transport, "
        "command = $command, args = $args, url = $url, header_names = $names, "
        "enabled = true, tools = [], enabled_tools = [], created_by = $created_by",
        {
            "name": name,
            "transport": transport,
            "names": names,
            "created_by": created_by,
            **fields,
        },
    )
    row = rows[0]
    scope = client.secret_scope(str(row["id"]))
    for key, value in (secrets or {}).items():
        await service_secret.set_secret(scope, key, value)
    return row


async def update_server(server_id: str, changes: Dict[str, Any]) -> Dict[str, Any]:
    row = await get_server(server_id)
    transport = changes.get("transport") or row["transport"]
    command = changes.get("command", row.get("command"))
    args = changes.get("args")
    args = list(args) if args is not None else list(row.get("args") or [])
    url = changes.get("url", row.get("url"))
    fields = await _validate(transport, command, args, url)
    scope = client.secret_scope(server_id)
    names = list(row.get("header_names") or [])
    address_changed = (
        transport != row["transport"]
        or fields["url"] != row.get("url")
        or fields["command"] != row.get("command")
    )
    if address_changed:
        # Stored tokens must not follow a new address (ADR-027): only the
        # values typed again in this request survive the change.
        typed = {k for k, v in (changes.get("secrets") or {}).items() if v}
        if not typed:
            await service_secret.delete_scope(scope)
            names = []
        else:
            for name in [n for n in names if n not in typed]:
                await service_secret.set_secret(scope, name, None)
                names.remove(name)
    for key, value in (changes.get("secrets") or {}).items():
        key = client.check_secret_name(key, transport)
        await service_secret.set_secret(scope, key, value or None)
        if value and key not in names:
            names.append(key)
        if not value and key in names:
            names.remove(key)
    values: Dict[str, Any] = {
        "transport": transport,
        "names": names,
        "enabled": bool(changes.get("enabled", row.get("enabled", True))),
        "name": (changes.get("name") or row["name"]).strip()[:60],
        **fields,
    }
    if "enabled_tools" in changes and changes["enabled_tools"] is not None:
        known = {tool["name"] for tool in row.get("tools") or []}
        unknown = [t for t in changes["enabled_tools"] if t not in known]
        if unknown:
            raise InvalidInputError(f"Unknown tool: {', '.join(unknown[:5])}")
        values["enabled_tools"] = list(dict.fromkeys(changes["enabled_tools"]))
    else:
        values["enabled_tools"] = list(row.get("enabled_tools") or [])
    rows = await repo_query(
        "UPDATE $id SET name = $name, transport = $transport, command = $command, "
        "args = $args, url = $url, header_names = $names, enabled = $enabled, "
        "enabled_tools = $enabled_tools, updated = time::now() RETURN AFTER",
        {**values, "id": ensure_record_id(server_id)},
    )
    return rows[0]


async def delete_server(server_id: str) -> None:
    await get_server(server_id)
    await repo_query("DELETE $id", {"id": ensure_record_id(server_id)})
    await service_secret.delete_scope(client.secret_scope(server_id))


async def refresh_tools(server_id: str) -> Dict[str, Any]:
    """Connect, list the tools and store them. Enabled tools that vanished
    are dropped; new tools start disabled."""
    row = await get_server(server_id)
    try:
        tools = await client.list_server_tools(row)
    except Exception as e:
        await repo_query(
            "UPDATE $id SET last_error = $error, updated = time::now()",
            {"id": ensure_record_id(server_id), "error": str(e)[:500]},
        )
        raise
    names = {tool["name"] for tool in tools}
    enabled = [name for name in row.get("enabled_tools") or [] if name in names]
    rows = await repo_query(
        "UPDATE $id SET tools = $tools, enabled_tools = $enabled, last_error = NONE, "
        "last_listed_at = time::now(), updated = time::now() RETURN AFTER",
        {"id": ensure_record_id(server_id), "tools": tools, "enabled": enabled},
    )
    return rows[0]
