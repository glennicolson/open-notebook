"""MCP servers the agents may use as tool providers (Settings, Tools)."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.permissions import acting_user_id, require_admin
from open_notebook.mcp_client import client
from open_notebook.mcp_client import store as mcp_store

# MCP servers and their tools are the instance's: admins only.
router = APIRouter(dependencies=[Depends(require_admin)])


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if isinstance(value, datetime) else str(value)


class McpToolInfo(BaseModel):
    name: str
    description: str = ""
    enabled: bool = False
    input_schema: Dict[str, Any] = {}


class McpServerResponse(BaseModel):
    id: str
    name: str
    transport: Literal["stdio", "http", "sse"]
    command: Optional[str] = None
    args: List[str] = []
    url: Optional[str] = None
    secret_names: List[str] = Field(
        [],
        description="Header (http/sse) or environment variable (stdio) names "
        "whose values are stored. Values are never returned.",
    )
    enabled: bool = True
    tools: List[McpToolInfo] = []
    last_error: Optional[str] = None
    last_listed_at: Optional[str] = None


def _response(row: Dict[str, Any]) -> McpServerResponse:
    enabled = set(row.get("enabled_tools") or [])
    return McpServerResponse(
        id=str(row["id"]),
        name=row["name"],
        transport=row["transport"],
        command=row.get("command"),
        args=list(row.get("args") or []),
        url=row.get("url"),
        secret_names=list(row.get("header_names") or []),
        enabled=bool(row.get("enabled", True)),
        tools=[
            McpToolInfo(
                name=t["name"],
                description=t.get("description") or "",
                enabled=t["name"] in enabled,
                input_schema=dict(t.get("input_schema") or {}),
            )
            for t in row.get("tools") or []
        ],
        last_error=row.get("last_error"),
        last_listed_at=_iso(row.get("last_listed_at")),
    )


class McpServerCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    transport: Literal["stdio", "http", "sse"]
    command: Optional[str] = Field(None, max_length=200)
    args: List[str] = Field(default_factory=list, max_length=client.MAX_ARGS)
    url: Optional[str] = Field(None, max_length=2000)
    secrets: Dict[str, str] = Field(
        default_factory=dict,
        description="Header names (http/sse) or environment variables (stdio) "
        "and their values; stored encrypted, never returned",
    )


class McpServerUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=60)
    transport: Optional[Literal["stdio", "http", "sse"]] = None
    command: Optional[str] = Field(None, max_length=200)
    args: Optional[List[str]] = Field(None, max_length=client.MAX_ARGS)
    url: Optional[str] = Field(None, max_length=2000)
    secrets: Optional[Dict[str, str]] = Field(
        None, description="Values to set; an empty value removes that secret"
    )
    enabled: Optional[bool] = None
    enabled_tools: Optional[List[str]] = None


class StdioPolicy(BaseModel):
    allowed_commands: List[str]
    env_var: str = client.STDIO_COMMANDS_ENV


@router.get("/mcp-servers/stdio-policy", response_model=StdioPolicy)
async def stdio_policy():
    """Which executables the operator allowed for stdio servers."""
    return StdioPolicy(allowed_commands=client.allowed_stdio_commands())


@router.get("/mcp-servers", response_model=List[McpServerResponse])
async def list_mcp_servers():
    return [_response(r) for r in await mcp_store.list_servers()]


@router.post("/mcp-servers", response_model=McpServerResponse)
async def create_mcp_server(body: McpServerCreate):
    row = await mcp_store.create_server(
        body.name,
        body.transport,
        command=body.command,
        args=body.args,
        url=body.url,
        secrets=body.secrets,
        created_by=acting_user_id(),
    )
    return _response(row)


@router.get("/mcp-servers/{server_id}", response_model=McpServerResponse)
async def get_mcp_server(server_id: str):
    return _response(await mcp_store.get_server(server_id))


@router.put("/mcp-servers/{server_id}", response_model=McpServerResponse)
async def update_mcp_server(server_id: str, body: McpServerUpdate):
    row = await mcp_store.update_server(server_id, body.model_dump(exclude_unset=True))
    return _response(row)


@router.delete("/mcp-servers/{server_id}")
async def delete_mcp_server(server_id: str):
    await mcp_store.delete_server(server_id)
    return {"message": "MCP server removed"}


@router.post("/mcp-servers/{server_id}/refresh", response_model=McpServerResponse)
async def refresh_mcp_server(server_id: str):
    """Connect to the server and list its tools (new tools start disabled)."""
    return _response(await mcp_store.refresh_tools(server_id))
