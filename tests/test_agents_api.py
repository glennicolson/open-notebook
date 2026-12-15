"""API for agents, research, MCP servers, integrations and webhooks, against
the in-memory SurrealDB (secrets kept in a dict, no network)."""

import json
import socket
from typing import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from langchain_core.messages import AIMessage

from open_notebook.agents.permissions import AgentSettings
from open_notebook.integrations.settings import IntegrationSettings
from tests.memdb import memory_database


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    def fake(host, *args, **kwargs):
        ip = "10.0.0.4" if str(host).endswith("internal.test") else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


@pytest.fixture
def secrets(monkeypatch):
    from open_notebook.domain import service_secret

    store: dict = {}

    async def get_secret(scope, name):
        return store.get((scope, name))

    async def set_secret(scope, name, value):
        if value:
            store[(scope, name)] = value
        else:
            store.pop((scope, name), None)

    async def secret_names(scope):
        return sorted(name for (s, name) in store if s == scope)

    async def delete_scope(scope):
        for key in [k for k in store if k[0] == scope]:
            store.pop(key)

    for name, fn in (
        ("get_secret", get_secret),
        ("set_secret", set_secret),
        ("secret_names", secret_names),
        ("delete_scope", delete_scope),
    ):
        monkeypatch.setattr(service_secret, name, fn)
    return store


@pytest_asyncio.fixture
async def client(secrets) -> AsyncIterator[httpx.AsyncClient]:
    AgentSettings.clear_instance()
    IntegrationSettings.clear_instance()
    async with memory_database() as db:
        await db.query("CREATE notebook:nb SET name = 'Energy', description = ''")
        from api.main import app

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as http:
            yield http
    AgentSettings.clear_instance()
    IntegrationSettings.clear_instance()


@pytest.mark.asyncio
async def test_tools_and_permission_settings(client):
    tools = (await client.get("/api/agents/tools")).json()
    by_name = {tool["name"]: tool for tool in tools}
    assert by_name["search_library"]["level"] == "always"
    assert by_name["send_email"]["level"] == "ask"
    assert by_name["browse"]["available"] is False
    response = await client.put(
        "/api/agents/settings",
        json={"permissions": {"send_email": "never", "create_note": "always"}},
    )
    assert response.status_code == 200
    assert response.json()["permissions"]["send_email"] == "never"
    tools = (await client.get("/api/agents/tools")).json()
    assert {t["name"]: t["level"] for t in tools}["send_email"] == "never"
    bad = await client.put("/api/agents/settings", json={"permissions": {"x": "never"}})
    assert bad.status_code == 400
    bad = await client.put(
        "/api/agents/settings", json={"permissions": {"send_email": "sometimes"}}
    )
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_agent_crud_export_import(client):
    created = await client.post(
        "/api/agents",
        json={
            "name": "Scout",
            "allowed_tools": ["web_search"],
            "notebook_ids": ["notebook:nb"],
        },
    )
    assert created.status_code == 200
    agent_id = created.json()["id"]
    exported = (await client.get(f"/api/agents/{agent_id}/export")).json()
    assert (
        exported["agent"]["name"] == "Scout" and "notebook_ids" not in exported["agent"]
    )
    imported = await client.post("/api/agents/import", json=exported)
    assert imported.json()["name"] == "Scout (2)"
    updated = await client.put(f"/api/agents/{agent_id}", json={"max_steps": 3})
    assert updated.json()["max_steps"] == 3 and updated.json()["name"] == "Scout"
    assert len((await client.get("/api/agents")).json()) == 2
    assert (await client.delete(f"/api/agents/{agent_id}")).status_code == 200
    assert (await client.get(f"/api/agents/{agent_id}")).status_code == 404


@pytest.mark.asyncio
async def test_conversation_stream_with_approval(client, monkeypatch):
    from open_notebook.agents import runner

    replies = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "c1",
                    "name": "create_note",
                    "args": {"title": "T", "content": "Body"},
                }
            ],
        ),
        AIMessage(content="Saved."),
    ]

    class Fake:
        def bind_tools(self, specs):
            return self

        async def ainvoke(self, payload):
            return replies.pop(0)

    original = runner.build_runtime

    async def build(run, emit=None, model=None):
        return await original(run, emit=emit, model=Fake())

    monkeypatch.setattr(runner, "build_runtime", build)
    run = (
        await client.post("/api/agents/runs", json={"notebook_id": "notebook:nb"})
    ).json()
    async with client.stream(
        "POST", f"/api/agents/runs/{run['id']}/stream", json={"message": "Note this"}
    ) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        events = [
            json.loads(line[6:])
            async for line in response.aiter_lines()
            if line.startswith("data: ")
        ]
    kinds = [e["type"] for e in events]
    assert "approval_required" in kinds and kinds[-1] == "done"
    detail = (await client.get(f"/api/agents/runs/{run['id']}")).json()
    assert detail["status"] == "awaiting_approval"
    [approval] = detail["approvals"]
    assert approval["tool"] == "create_note"

    import open_notebook.domain.notebook as notebook_module

    monkeypatch.setattr(notebook_module, "submit_command", lambda *a, **k: None)
    turn = await client.post(
        f"/api/agents/runs/{run['id']}/turn", json={"decisions": {"c1": True}}
    )
    assert turn.json()["status"] == "idle"
    notes = (
        await client.get("/api/notes", params={"notebook_id": "notebook:nb"})
    ).json()
    assert [n["title"] for n in notes] == ["T"]
    bad = await client.post(f"/api/agents/runs/{run['id']}/turn", json={})
    assert bad.status_code == 400


@pytest.mark.asyncio
async def test_mcp_server_validation(client, monkeypatch):
    from open_notebook.mcp_client import client as mcp_client

    monkeypatch.delenv(mcp_client.STDIO_COMMANDS_ENV, raising=False)
    stdio = await client.post(
        "/api/mcp-servers",
        json={"name": "Local", "transport": "stdio", "command": "npx"},
    )
    assert stdio.status_code == 400
    http = await client.post(
        "/api/mcp-servers",
        json={
            "name": "Remote",
            "transport": "http",
            "url": "https://mcp.example.com/mcp",
            "secrets": {"Authorization": "Bearer test-token"},
        },
    )
    assert http.status_code == 200
    body = http.json()
    assert body["secret_names"] == ["Authorization"]
    assert "test-token" not in json.dumps(body)
    policy = (await client.get("/api/mcp-servers/stdio-policy")).json()
    assert policy["allowed_commands"] == []


@pytest.mark.asyncio
async def test_integration_passwords_are_write_only(client, secrets):
    response = await client.put(
        "/api/integrations/settings",
        json={
            "smtp_host": "smtp.example.com",
            "smtp_from": "notebook@example.org",
            "smtp_password": "test-password",
            "caldav_url": "https://dav.example.com/cal/",
            "caldav_password": "test-password-2",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["smtp_password_set"] and body["caldav_password_set"]
    assert "test-password" not in json.dumps(body)
    # A new server drops the stored password unless it is entered again.
    moved = await client.put(
        "/api/integrations/settings", json={"smtp_host": "mail.example.net"}
    )
    assert moved.json()["smtp_password_set"] is False
    assert moved.json()["caldav_password_set"] is True
    bad = await client.put("/api/integrations/settings", json={"smtp_host": "a/b"})
    assert bad.status_code == 400
    ics = await client.post(
        "/api/integrations/calendar/ics",
        json={"title": "Review", "start": "2026-05-01T09:00:00Z"},
    )
    assert ics.headers["content-type"].startswith("text/calendar")
    assert "SUMMARY:Review" in ics.text


@pytest.mark.asyncio
async def test_webhook_api(client):
    events = (await client.get("/api/webhooks/events")).json()
    assert "research.finished" in {e["name"] for e in events}
    private = await client.post(
        "/api/webhooks",
        json={"url": "http://hooks.internal.test/x", "events": ["note.created"]},
    )
    assert private.status_code == 400
    created = await client.post(
        "/api/webhooks",
        json={
            "name": "Zap",
            "url": "https://hooks.example.com/x",
            "events": ["note.created"],
        },
    )
    assert created.status_code == 200
    assert created.json()["secret"].startswith("whsec_")
    listed = (await client.get("/api/webhooks")).json()
    assert "secret" not in listed[0]
    hook_id = created.json()["id"]
    rotated = (await client.post(f"/api/webhooks/{hook_id}/rotate-secret")).json()
    assert rotated["secret"] != created.json()["secret"]
    assert (await client.get(f"/api/webhooks/{hook_id}/deliveries")).json() == []
    assert (await client.delete(f"/api/webhooks/{hook_id}")).status_code == 200


@pytest.mark.asyncio
async def test_research_endpoints(client, monkeypatch):
    from api.routers import research as research_router

    submitted = []

    async def submit(name, args):
        submitted.append((name, args))
        return "command:1"

    monkeypatch.setattr(research_router, "_submit", submit)
    started = await client.post(
        "/api/notebooks/notebook:nb/research",
        json={"question": "Battery prices?", "config": {"breadth": 2}},
    )
    assert started.status_code == 200
    run = started.json()
    assert submitted == [("deep_research", {"run_id": run["id"]})]
    assert run["config"]["breadth"] == 2
    listed = (await client.get("/api/notebooks/notebook:nb/research")).json()
    assert [r["id"] for r in listed] == [run["id"]]
    cancelled = (await client.post(f"/api/research/runs/{run['id']}/cancel")).json()
    assert cancelled["status"] == "cancelled"
    bad = await client.post(
        "/api/notebooks/notebook:nb/research",
        json={"question": "q", "config": {"breadth": 50}},
    )
    assert bad.status_code == 422

    schedule = await client.post(
        "/api/research/schedules",
        json={
            "name": "Weekly",
            "notebook_id": "notebook:nb",
            "query": "battery prices",
            "mode": "search",
            "spec": {"kind": "cron", "expr": "0 7 * * 1"},
        },
    )
    assert schedule.status_code == 200
    assert schedule.json()["next_run_at"]
    schedule_id = schedule.json()["id"]
    run_now = await client.post(f"/api/research/schedules/{schedule_id}/run")
    assert run_now.json() == {"command_id": "command:1"}
    assert submitted[-1] == (
        "run_scheduled_research",
        {"schedule_id": schedule_id, "trigger": "manual"},
    )
    assert (
        await client.delete(f"/api/research/schedules/{schedule_id}")
    ).status_code == 200
