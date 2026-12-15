"""Connecting to an MCP server: stdio, streamable HTTP or SSE.

Safety rules (also in docs/5-CONFIGURATION/security.md):

- **stdio** starts a program on this machine. Only executables the operator
  lists in ``OPEN_NOTEBOOK_MCP_STDIO_COMMANDS`` (comma-separated bare names,
  e.g. ``npx,uvx``) may be started; with the variable unset, stdio servers are
  refused. The program gets a minimal environment (PATH, HOME, USER, ...)
  plus the variables stored for that server as credentials, never the API's
  own environment (which holds the encryption key).
- **HTTP / SSE** addresses go through ``validate_url`` (the person's own
  choice, so private addresses are allowed); redirects are not followed, and
  in local-only mode a non-local address is refused. Header values (tokens)
  are credentials, encrypted and never returned.
- Every operation has a time limit; tool output is capped.
"""

import os
import re
import shutil
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, AsyncIterator, Callable, Dict, List, Optional

import httpx
from loguru import logger

from open_notebook.domain import service_secret
from open_notebook.exceptions import (
    ConfigurationError,
    ExternalServiceError,
    InvalidInputError,
)
from open_notebook.observability.destinations import destination_for_url
from open_notebook.observability.local_only import (
    LOCAL_ONLY_REQUEST_HOOKS,
    enforce_destination,
)

STDIO_COMMANDS_ENV = "OPEN_NOTEBOOK_MCP_STDIO_COMMANDS"
LIST_TIMEOUT_SECONDS = 30.0
CALL_TIMEOUT_SECONDS = 60.0
MAX_OUTPUT_CHARS = 20_000
MAX_ARGS = 30
MAX_ARG_CHARS = 500
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_HEADER_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def secret_scope(server_id: str) -> str:
    return f"mcp:{server_id}"


def allowed_stdio_commands() -> List[str]:
    raw = os.getenv(STDIO_COMMANDS_ENV) or ""
    return [name.strip() for name in raw.split(",") if name.strip()]


def check_stdio(command: str, args: List[str]) -> str:
    """Validate a stdio server definition. Returns the resolved executable."""
    command = (command or "").strip()
    allowed = allowed_stdio_commands()
    if not allowed:
        raise InvalidInputError(
            "Local (stdio) MCP servers are turned off. The operator can allow "
            f"programs by name in {STDIO_COMMANDS_ENV} (for example 'npx,uvx')."
        )
    if not command or os.sep in command or "/" in command or command not in allowed:
        raise InvalidInputError(
            f"'{command}' is not an allowed program. Allowed: {', '.join(allowed)}"
        )
    if len(args) > MAX_ARGS or any(len(arg) > MAX_ARG_CHARS for arg in args):
        raise InvalidInputError("Too many or too long arguments")
    if any("\x00" in arg for arg in args):
        raise InvalidInputError("Arguments cannot contain NUL characters")
    resolved = shutil.which(command)
    if not resolved:
        raise ConfigurationError(f"'{command}' is not installed on the server")
    return resolved


def check_secret_name(name: str, transport: str) -> str:
    name = (name or "").strip()
    pattern = _NAME_RE if transport == "stdio" else _HEADER_RE
    if not pattern.match(name):
        kind = "environment variable" if transport == "stdio" else "header"
        raise InvalidInputError(f"'{name[:64]}' is not a valid {kind} name")
    if transport != "stdio" and name.lower() in ("host", "content-length", "cookie"):
        raise InvalidInputError(f"The {name} header cannot be set")
    return name


async def check_url(url: str) -> str:
    from open_notebook.utils.url_validation import validate_url

    url = (url or "").strip()
    try:
        await validate_url(url, "MCP server")
    except ValueError as e:
        raise InvalidInputError(str(e)) from e
    return url


def _http_client_factory(
    headers: Optional[Dict[str, str]] = None,
    timeout: Optional[httpx.Timeout] = None,
    auth: Optional[httpx.Auth] = None,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers=headers,
        timeout=timeout or httpx.Timeout(30.0, read=300.0),
        auth=auth,
        follow_redirects=False,
        event_hooks=LOCAL_ONLY_REQUEST_HOOKS,  # type: ignore[arg-type]
    )


SessionFactory = Callable[[Dict[str, Any]], Any]


@asynccontextmanager
async def _real_session(server: Dict[str, Any]) -> AsyncIterator[Any]:
    from mcp import ClientSession

    transport = server.get("transport")
    secrets = await service_secret.get_secrets(secret_scope(str(server["id"])))
    if transport == "stdio":
        from mcp.client.stdio import (
            StdioServerParameters,
            get_default_environment,
            stdio_client,
        )

        executable = check_stdio(
            str(server.get("command") or ""), list(server.get("args") or [])
        )
        env = {**get_default_environment(), **secrets}
        params = StdioServerParameters(
            command=executable, args=list(server.get("args") or []), env=env
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(
                read,
                write,
                read_timeout_seconds=timedelta(seconds=CALL_TIMEOUT_SECONDS),
            ) as session:
                await session.initialize()
                yield session
        return

    url = await check_url(str(server.get("url") or ""))
    await enforce_destination(
        destination_for_url(url),
        kind="fetch",
        provider="mcp",
        what=f"the MCP server '{server.get('name')}'",
    )
    if transport == "sse":
        from mcp.client.sse import sse_client

        async with sse_client(
            url, headers=secrets, httpx_client_factory=_http_client_factory
        ) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session
        return
    if transport == "http":
        from mcp.client.streamable_http import streamablehttp_client

        async with streamablehttp_client(
            url, headers=secrets, httpx_client_factory=_http_client_factory
        ) as (read, write, _session_id):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session
        return
    raise InvalidInputError(f"Unknown MCP transport '{transport}'")


# Tests replace this with an in-memory server session.
session_factory: SessionFactory = _real_session


def open_session(server: Dict[str, Any]) -> Any:
    return session_factory(server)


def _schema(tool: Any) -> Dict[str, Any]:
    schema = getattr(tool, "inputSchema", None) or {}
    return dict(schema) if isinstance(schema, dict) else {}


async def list_server_tools(server: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Connect and list the server's tools as plain dicts."""
    import asyncio

    async def _list() -> List[Dict[str, Any]]:
        async with open_session(server) as session:
            result = await session.list_tools()
            tools = []
            for tool in result.tools:
                annotations = getattr(tool, "annotations", None)
                tools.append(
                    {
                        "name": tool.name,
                        "description": (tool.description or "")[:1000],
                        "input_schema": _schema(tool),
                        "read_only": bool(
                            getattr(annotations, "readOnlyHint", False)
                            if annotations
                            else False
                        ),
                    }
                )
            return tools

    try:
        return await asyncio.wait_for(_list(), timeout=LIST_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as e:
        raise ExternalServiceError("The MCP server did not answer in time") from e


def _content_text(result: Any) -> str:
    parts: List[str] = []
    for item in getattr(result, "content", None) or []:
        kind = getattr(item, "type", "")
        if kind == "text":
            parts.append(str(getattr(item, "text", "")))
        elif kind == "resource":
            resource = getattr(item, "resource", None)
            parts.append(str(getattr(resource, "text", "") or f"[resource {kind}]"))
        else:
            parts.append(f"[{kind or 'content'} omitted]")
    structured = getattr(result, "structuredContent", None)
    if not parts and structured:
        import json

        parts.append(json.dumps(structured, default=str))
    text = "\n".join(parts).strip()
    if len(text) > MAX_OUTPUT_CHARS:
        text = text[:MAX_OUTPUT_CHARS] + "\n[output truncated]"
    return text


async def call_server_tool(
    server: Dict[str, Any], tool_name: str, arguments: Dict[str, Any]
) -> str:
    """Call one tool and return its text output (raises if the tool errs)."""
    import asyncio

    async def _call() -> str:
        async with open_session(server) as session:
            result = await session.call_tool(tool_name, arguments or {})
            text = _content_text(result)
            if getattr(result, "isError", False):
                raise ExternalServiceError(
                    f"The MCP tool '{tool_name}' failed: {text[:500]}"
                )
            return text or "(no output)"

    try:
        return await asyncio.wait_for(_call(), timeout=CALL_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as e:
        raise ExternalServiceError(
            f"The MCP tool '{tool_name}' did not answer in time"
        ) from e
    except (ExternalServiceError, InvalidInputError, ConfigurationError):
        raise
    except Exception as e:
        logger.warning(f"MCP call {tool_name} failed: {e}")
        raise ExternalServiceError(f"The MCP tool '{tool_name}' failed: {e}") from e
