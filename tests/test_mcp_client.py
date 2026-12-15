"""The MCP client against an in-process MCP server (official SDK, in memory).

No subprocess is started and nothing goes over the network: the client's
session factory is replaced by the SDK's in-memory transport.
"""

import socket

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session

from open_notebook.agents.tools import mcp_tools
from open_notebook.exceptions import ExternalServiceError, InvalidInputError
from open_notebook.mcp_client import client
from open_notebook.mcp_client import store as mcp_store
from tests.memdb import memory_database


def build_server() -> FastMCP:
    server = FastMCP("test-tools")

    @server.tool()
    def add(a: int, b: int) -> str:
        """Add two numbers."""
        return str(a + b)

    @server.tool()
    def shout(text: str) -> str:
        """Upper-case a text."""
        return text.upper()

    @server.tool()
    def broken() -> str:
        """Always fails."""
        raise RuntimeError("tool exploded")

    return server


@pytest.fixture
def in_memory(monkeypatch):
    server = build_server()
    opened = []

    def factory(row):
        opened.append(row)
        return create_connected_server_and_client_session(server)

    monkeypatch.setattr(client, "session_factory", factory)
    return opened


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    def fake(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


@pytest.fixture
def secrets(monkeypatch):
    store: dict = {}

    async def set_secret(scope, name, value):
        if value:
            store[(scope, name)] = value
        else:
            store.pop((scope, name), None)

    async def delete_scope(scope):
        for key in [k for k in store if k[0] == scope]:
            store.pop(key)

    monkeypatch.setattr(mcp_store.service_secret, "set_secret", set_secret)
    monkeypatch.setattr(mcp_store.service_secret, "delete_scope", delete_scope)
    return store


SERVER = {
    "id": "mcp_server:t",
    "name": "Test",
    "transport": "http",
    "url": "https://mcp.example.com/mcp",
}


@pytest.mark.asyncio
async def test_list_and_call_tools(in_memory):
    tools = await client.list_server_tools(SERVER)
    names = {tool["name"] for tool in tools}
    assert names == {"add", "shout", "broken"}
    add = next(tool for tool in tools if tool["name"] == "add")
    assert add["description"] == "Add two numbers."
    assert set(add["input_schema"]["properties"]) == {"a", "b"}
    assert await client.call_server_tool(SERVER, "add", {"a": 2, "b": 3}) == "5"
    assert await client.call_server_tool(SERVER, "shout", {"text": "hi"}) == "HI"


@pytest.mark.asyncio
async def test_tool_errors_are_typed(in_memory):
    with pytest.raises(ExternalServiceError):
        await client.call_server_tool(SERVER, "broken", {})


def test_stdio_needs_the_operator_allow_list(monkeypatch):
    monkeypatch.delenv(client.STDIO_COMMANDS_ENV, raising=False)
    with pytest.raises(InvalidInputError):
        client.check_stdio("python3", [])
    monkeypatch.setenv(client.STDIO_COMMANDS_ENV, "python3")
    assert client.check_stdio("python3", ["-c", "pass"])
    for bad in ("/bin/sh", "sh", "../python3", ""):
        with pytest.raises(InvalidInputError):
            client.check_stdio(bad, [])
    with pytest.raises(InvalidInputError):
        client.check_stdio("python3", ["x"] * (client.MAX_ARGS + 1))


def test_secret_names():
    assert client.check_secret_name("Authorization", "http") == "Authorization"
    assert client.check_secret_name("API_TOKEN", "stdio") == "API_TOKEN"
    for name, transport in (("Bad Header", "http"), ("Host", "http"), ("1X", "stdio")):
        with pytest.raises(InvalidInputError):
            client.check_secret_name(name, transport)


@pytest.mark.asyncio
async def test_store_lists_tools_and_agents_see_only_enabled_ones(in_memory, secrets):
    async with memory_database():
        row = await mcp_store.create_server(
            "Test Tools",
            "http",
            url="https://mcp.example.com/mcp",
            secrets={"Authorization": "Bearer test-token"},
        )
        server_id = str(row["id"])
        assert row["header_names"] == ["Authorization"]
        assert secrets[(client.secret_scope(server_id), "Authorization")]

        row = await mcp_store.refresh_tools(server_id)
        assert {t["name"] for t in row["tools"]} == {"add", "shout", "broken"}
        assert row["enabled_tools"] == []  # new tools start disabled
        assert await mcp_tools() == []

        await mcp_store.update_server(server_id, {"enabled_tools": ["add"]})
        [tool] = await mcp_tools()
        assert tool.name == "mcp__test_tools__add"
        assert tool.risk == "external" and tool.group == "mcp"
        output = await tool.run(None, {"a": 40, "b": 2})  # type: ignore[arg-type]
        assert "42" in output and "<untrusted_content" in output

        with pytest.raises(InvalidInputError):
            await mcp_store.update_server(server_id, {"enabled_tools": ["nope"]})

        # A new address drops the stored headers unless they are re-entered.
        await mcp_store.update_server(
            server_id, {"url": "https://other.example.com/mcp"}
        )
        assert secrets == {}
        row = await mcp_store.get_server(server_id)
        assert row["header_names"] == []

        await mcp_store.update_server(server_id, {"enabled": False})
        assert await mcp_tools() == []

        with pytest.raises(InvalidInputError):
            await mcp_store.create_server(
                "test tools", "http", url="https://x.example.com"
            )
        await mcp_store.delete_server(server_id)
        assert await mcp_store.list_servers() == []


@pytest.mark.asyncio
async def test_saved_headers_are_removed_one_at_a_time(in_memory, secrets):
    async with memory_database():
        row = await mcp_store.create_server(
            "Headers",
            "http",
            url="https://mcp.example.com/mcp",
            secrets={"Authorization": "Bearer test-token", "X-Team": "test-team"},
        )
        server_id = str(row["id"])
        scope = client.secret_scope(server_id)

        row = await mcp_store.update_server(server_id, {"secrets": {"X-Team": ""}})
        assert row["header_names"] == ["Authorization"]
        assert set(secrets) == {(scope, "Authorization")}

        # Removing one header while the address changes must not let the
        # other saved header follow the new address.
        await mcp_store.update_server(server_id, {"secrets": {"X-Team": "test-team"}})
        row = await mcp_store.update_server(
            server_id,
            {"url": "https://other.example.com/mcp", "secrets": {"X-Team": ""}},
        )
        assert row["header_names"] == []
        assert secrets == {}

        # Re-entered values survive an address change; the others do not.
        await mcp_store.update_server(
            server_id,
            {"secrets": {"Authorization": "Bearer test-token", "X-Team": "t"}},
        )
        row = await mcp_store.update_server(
            server_id,
            {
                "url": "https://third.example.com/mcp",
                "secrets": {"Authorization": "Bearer test-token-2"},
            },
        )
        assert row["header_names"] == ["Authorization"]
        assert set(secrets) == {(scope, "Authorization")}
        await mcp_store.delete_server(server_id)


@pytest.mark.asyncio
async def test_refresh_failure_is_recorded(monkeypatch, secrets):
    def failing(row):
        raise ExternalServiceError("connection refused")

    monkeypatch.setattr(client, "session_factory", failing)
    async with memory_database():
        row = await mcp_store.create_server("X", "http", url="https://mcp.example.com/")
        with pytest.raises(ExternalServiceError):
            await mcp_store.refresh_tools(str(row["id"]))
        row = await mcp_store.get_server(str(row["id"]))
        assert "connection refused" in row["last_error"]
