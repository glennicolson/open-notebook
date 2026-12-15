"""Built-in MCP server (/mcp): tools through an in-process MCP client, the
Streamable HTTP endpoint, and its authentication (ADR-041)."""

# Mocks and MCP results are loosely typed; a wrong shape fails the test anyway.
# mypy: disable-error-code="union-attr,index,attr-defined,arg-type,operator"

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from mcp.shared.memory import create_connected_server_and_client_session

from api.mcp_server import mcp
from open_notebook.clients.answering import Answer, Citation
from tests.memdb import memory_database

EXPECTED_TOOLS = {
    "list_notebooks",
    "search_notebooks",
    "search_library",
    "ask_library",
    "get_source",
    "add_source",
    "create_note",
    "list_artifact_types",
    "list_artifacts",
    "get_artifact",
    "create_artifact",
    "podcast_status",
}

MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


def _payload(result) -> object:
    """The JSON a tool returned (FastMCP sends it as text content)."""
    assert not result.isError, result.content
    if result.structuredContent is not None:
        content = result.structuredContent
        return content.get("result", content)
    return json.loads(result.content[0].text)


@pytest.mark.asyncio
async def test_lists_every_tool_with_annotations():
    async with create_connected_server_and_client_session(mcp._mcp_server) as client:
        tools = (await client.list_tools()).tools
    names = {t.name for t in tools}
    assert EXPECTED_TOOLS <= names
    by_name = {t.name: t for t in tools}
    assert by_name["ask_library"].annotations.readOnlyHint is True
    assert by_name["add_source"].annotations.readOnlyHint is False


@pytest.mark.asyncio
async def test_list_and_search_notebooks_read_the_database():
    async with memory_database() as db:
        await db.query(
            "CREATE notebook:a SET name = 'Marine biology', description = 'Reefs', archived = false;"
            "CREATE notebook:b SET name = 'Old', description = '', archived = true;"
        )
        async with create_connected_server_and_client_session(
            mcp._mcp_server
        ) as client:
            listed = _payload(await client.call_tool("list_notebooks", {}))
            everything = _payload(
                await client.call_tool("list_notebooks", {"include_archived": True})
            )
            found = _payload(
                await client.call_tool("search_notebooks", {"query": "reef"})
            )
    assert [n["id"] for n in listed] == ["notebook:a"]
    assert {n["id"] for n in everything} == {"notebook:a", "notebook:b"}
    assert [n["name"] for n in found] == ["Marine biology"]


@pytest.mark.asyncio
async def test_ask_library_returns_answer_and_citations():
    answer = Answer(
        answer="Coral bleaches when water warms [source:abc].",
        citations=[
            Citation(
                ref="source:abc",
                kind="source",
                id="source:abc",
                title="Reef report",
                web_path="/sources/source%3Aabc",
            )
        ],
        context_items=1,
    )
    with patch("api.mcp_server.answer_question", AsyncMock(return_value=answer)) as ask:
        async with create_connected_server_and_client_session(
            mcp._mcp_server
        ) as client:
            result = _payload(
                await client.call_tool(
                    "ask_library",
                    {
                        "question": "Why do corals bleach?",
                        "notebook_ids": ["notebook:a"],
                    },
                )
            )
    ask.assert_awaited_once_with("Why do corals bleach?", ["notebook:a"], feature="mcp")
    assert result["citations"][0]["title"] == "Reef report"


@pytest.mark.asyncio
async def test_add_source_goes_through_capture():
    with patch("api.mcp_server.capture", AsyncMock(return_value="source:new")) as cap:
        async with create_connected_server_and_client_session(
            mcp._mcp_server
        ) as client:
            result = _payload(
                await client.call_tool(
                    "add_source",
                    {"notebook_id": "notebook:a", "url": "https://example.com/paper"},
                )
            )
    assert result == {"source_id": "source:new", "status": "queued"}
    cap.assert_awaited_once_with(
        "notebook:a", url="https://example.com/paper", text=None, title=None
    )


@pytest.mark.asyncio
async def test_tool_errors_come_back_as_tool_errors():
    async with create_connected_server_and_client_session(mcp._mcp_server) as client:
        result = await client.call_tool("get_source", {"source_id": "note:abc"})
    assert result.isError
    assert "source id" in result.content[0].text


@pytest.mark.asyncio
async def test_get_source_reads_text_and_notebooks():
    async with memory_database() as db:
        await db.query(
            "CREATE notebook:a SET name = 'Reefs', description = '', archived = false;"
            "CREATE source:s1 SET title = 'Reef report', full_text = 'Corals bleach in heat.',"
            " asset = { url: 'https://example.com/r' }, topics = [];"
            "RELATE source:s1->reference->notebook:a;"
        )
        async with create_connected_server_and_client_session(
            mcp._mcp_server
        ) as client:
            result = _payload(
                await client.call_tool(
                    "get_source", {"source_id": "source:s1", "max_chars": 6}
                )
            )
    assert result["title"] == "Reef report"
    assert result["text"] == "Corals"
    assert result["truncated"] is True
    assert result["url"] == "https://example.com/r"
    assert result["notebooks"] == [{"id": "notebook:a", "name": "Reefs"}]


def _rpc(method: str, params: dict | None = None, id_: int = 1) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


INIT = _rpc(
    "initialize",
    {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test-client", "version": "0"},
    },
)


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_http_endpoint_speaks_streamable_http(client):
    response = client.post("/mcp", json=INIT, headers=MCP_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["result"]["serverInfo"]["name"] == "Open Notebook"

    listed = client.post(
        "/mcp",
        json=_rpc("tools/list", id_=2),
        headers={**MCP_HEADERS, "mcp-protocol-version": "2025-06-18"},
    )
    assert listed.status_code == 200
    assert EXPECTED_TOOLS <= {t["name"] for t in listed.json()["result"]["tools"]}


def _login_on():
    from api.auth_login import SOURCE_DATABASE, LoginConfig

    return LoginConfig(source=SOURCE_DATABASE, session_secret="s", users=1)


def test_http_endpoint_requires_the_bearer_when_a_login_is_set(client):
    with patch("api.auth.get_login_config", AsyncMock(return_value=_login_on())):
        missing = client.post("/mcp", json=INIT, headers=MCP_HEADERS)
        wrong = client.post(
            "/mcp", json=INIT, headers={**MCP_HEADERS, "Authorization": "Bearer nope"}
        )
    assert missing.status_code == 401
    assert wrong.status_code == 401


def _key_principal(notebook_ids=None):
    from api.principal import KIND_ACCESS_KEY, Principal

    return Principal(
        kind=KIND_ACCESS_KEY,
        role="admin",
        user_id="user:tester",
        username="tester",
        key_id="access_key:test",
        notebook_ids=notebook_ids,
    )


def test_http_endpoint_accepts_a_valid_bearer(client):
    with (
        patch("api.auth.get_login_config", AsyncMock(return_value=_login_on())),
        patch(
            "api.auth.access_keys.authenticate_access_key",
            AsyncMock(return_value=(_key_principal(), False)),
        ),
    ):
        response = client.post(
            "/mcp",
            json=INIT,
            headers={**MCP_HEADERS, "Authorization": "Bearer onk_test-access-key"},
        )
    assert response.status_code == 200
    assert response.json()["result"]["serverInfo"]["name"] == "Open Notebook"
