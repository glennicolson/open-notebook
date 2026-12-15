"""Connector records, syncs and re-sync against an in-memory SurrealDB."""

import socket
from typing import Any, Dict, List

import httpx
import pytest
import pytest_asyncio

from open_notebook.connectors import service
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError
from tests.memdb import memory_database

PAGE_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
PAGE_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", "test-key")

    def fake(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


@pytest_asyncio.fixture
async def db():
    async with memory_database() as database:
        await repo_query("CREATE notebook:n1 SET name = 'N', description = ''")
        yield database


class NotionState:
    """A tiny fake Notion workspace whose pages can be edited."""

    def __init__(self) -> None:
        self.pages: Dict[str, Dict[str, str]] = {
            PAGE_A: {
                "title": "Alpha",
                "body": "First line\nSecond line",
                "edited": "t1",
            },
            PAGE_B: {"title": "Beta", "body": "Beta body", "edited": "t1"},
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/users/me":
            return httpx.Response(200, json={"name": "Workspace"})
        for page_id, page in self.pages.items():
            if path == f"/v1/pages/{page_id}":
                return httpx.Response(
                    200,
                    json={
                        "object": "page",
                        "id": page_id,
                        "last_edited_time": page["edited"],
                        "parent": {"type": "workspace"},
                        "properties": {
                            "title": {
                                "type": "title",
                                "title": [{"plain_text": page["title"]}],
                            }
                        },
                    },
                )
            if path == f"/v1/blocks/{page_id}/children":
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "id": f"{page_id}-p{i}",
                                "type": "paragraph",
                                "paragraph": {"rich_text": [{"plain_text": line}]},
                            }
                            for i, line in enumerate(page["body"].split("\n"))
                        ],
                        "has_more": False,
                    },
                )
        return httpx.Response(404, json={})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


def recording_ingest(log: List[Dict[str, Any]]):
    async def ingest(notebook_id: str, **kwargs: Any) -> str:
        log.append({"notebook_id": notebook_id, **kwargs})
        rows = await repo_query(
            "CREATE source SET title = $title, full_text = $text, origin = $origin",
            {
                "title": kwargs.get("title"),
                "text": kwargs.get("content"),
                "origin": kwargs.get("origin"),
            },
        )
        source_id = str(rows[0]["id"])
        await repo_query(
            "RELATE $source->reference->notebook:n1",
            {"source": ensure_record_id(source_id)},
        )
        return source_id

    return ingest


@pytest.mark.asyncio
async def test_secrets_are_encrypted_and_never_listed(db):
    row = await service.create_connector(
        "notion", "Work", {}, {"token": "secret-test-token"}
    )
    stored = (
        await repo_query(
            "SELECT secret FROM $id", {"id": ensure_record_id(str(row["id"]))}
        )
    )[0]
    assert "secret-test-token" not in str(stored["secret"])
    assert service.secret_presence(row) == {"token": True}
    with pytest.raises(InvalidInputError):
        await service.create_connector("notion", "Work", {}, {})
    # A blank secret keeps the stored one.
    updated = await service.update_connector(
        str(row["id"]), name="Renamed", secrets={"token": ""}
    )
    assert updated["name"] == "Renamed"
    assert service._decrypt(updated) == {"token": "secret-test-token"}


@pytest.mark.asyncio
async def test_new_address_needs_the_token_again(db):
    row = await service.create_connector(
        "paperless", "P", {"base_url": "http://paperless.example.org"}, {"token": "t1"}
    )
    with pytest.raises(InvalidInputError, match="again"):
        await service.update_connector(
            str(row["id"]), config={"base_url": "http://other.example.org"}
        )
    moved = await service.update_connector(
        str(row["id"]),
        config={"base_url": "http://other.example.org"},
        secrets={"token": "t2"},
    )
    assert moved["config"]["base_url"] == "http://other.example.org"
    assert service._decrypt(moved) == {"token": "t2"}


@pytest.mark.asyncio
async def test_oauth_connector_starts_unauthorized(db):
    row = await service.create_connector(
        "google_drive", "Drive", {}, {"client_id": "cid", "client_secret": "cs"}
    )
    assert row["status"] == "needs_auth"
    assert service.secret_presence(row)["authorized"] is False
    url = await service.oauth_start(
        str(row["id"]), "https://notebook.example.org/settings/connectors/oauth"
    )
    assert url.startswith("https://accounts.google.com/")
    stored = service._decrypt(await service.get_connector(str(row["id"])))
    assert stored["oauth_state"] and stored["oauth_verifier"]


@pytest.mark.asyncio
async def test_sync_adds_new_items_then_updates_changed_ones(db):
    notion = NotionState()
    row = await service.create_connector("notion", "Work", {}, {"token": "tok"})
    sync = await service.create_sync(
        "notebook:n1", str(row["id"]), {"page_ids": [PAGE_A, PAGE_B]}
    )
    schedules = await repo_query("SELECT * FROM schedule WHERE kind = 'connector_sync'")
    assert len(schedules) == 1 and schedules[0]["target"] == str(sync["id"])

    log: List[Dict[str, Any]] = []
    async with notion.client() as client:
        first = await service.run_sync(
            str(sync["id"]), client=client, ingest=recording_ingest(log)
        )
        assert first["status"] == "ok" and first["added"] == 2
        assert log[0]["origin"]["kind"] == "connector"
        assert log[0]["origin"]["external_id"] == PAGE_A

        again = await service.run_sync(
            str(sync["id"]), client=client, ingest=recording_ingest(log)
        )
        assert again["added"] == 0 and again["updated"] == 0

        notion.pages[PAGE_A]["body"] = "First line\nSecond line, edited"
        notion.pages[PAGE_A]["edited"] = "t2"
        third = await service.run_sync(
            str(sync["id"]), client=client, ingest=recording_ingest(log)
        )
    assert third["updated"] == 1 and third["added"] == 0
    sources = await repo_query(
        "SELECT * FROM source WHERE origin.external_id = $id", {"id": PAGE_A}
    )
    assert len(sources) == 1
    assert "Second line, edited" in sources[0]["full_text"]
    assert sources[0]["remote_version"] == "t2"
    changes = await repo_query("SELECT * FROM source_change")
    assert len(changes) == 1 and changes[0]["changed_ranges"]
    current = await service.get_sync(str(sync["id"]))
    assert current["total_added"] == 2 and current["last_status"] == "ok"


@pytest.mark.asyncio
async def test_failed_item_is_retried_next_run(db):
    notion = NotionState()
    row = await service.create_connector("notion", "Work", {}, {"token": "tok"})
    sync = await service.create_sync(
        "notebook:n1", str(row["id"]), {"page_ids": [PAGE_A]}, auto_sync=False
    )
    assert not await repo_query("SELECT * FROM schedule")

    async def broken(notebook_id: str, **kwargs: Any) -> str:
        raise InvalidInputError("processing refused")

    async with notion.client() as client:
        result = await service.run_sync(str(sync["id"]), client=client, ingest=broken)
        assert (
            result["status"] == "error" and "processing refused" in result["errors"][0]
        )
        log: List[Dict[str, Any]] = []
        retry = await service.run_sync(
            str(sync["id"]), client=client, ingest=recording_ingest(log)
        )
    assert retry["added"] == 1


@pytest.mark.asyncio
async def test_refresh_one_connector_source(db):
    from open_notebook.resync import check_source

    notion = NotionState()
    row = await service.create_connector("notion", "Work", {}, {"token": "tok"})
    sync = await service.create_sync(
        "notebook:n1", str(row["id"]), {"page_ids": [PAGE_B]}
    )
    log: List[Dict[str, Any]] = []
    async with notion.client() as client:
        await service.run_sync(
            str(sync["id"]), client=client, ingest=recording_ingest(log)
        )
    source_id = str((await repo_query("SELECT VALUE source FROM connector_item"))[0])
    notion.pages[PAGE_B]["edited"] = "t9"
    notion.pages[PAGE_B]["body"] = "Beta body rewritten"

    async with notion.client() as client:
        result = await check_source(source_id, client=client)
    assert result["status"] == "updated"
    text = await repo_query(
        "SELECT VALUE full_text FROM $id", {"id": ensure_record_id(source_id)}
    )
    assert "rewritten" in str(text)


@pytest.mark.asyncio
async def test_deleting_the_notebook_removes_its_syncs(db):
    row = await service.create_connector("notion", "Work", {}, {"token": "tok"})
    await service.create_sync("notebook:n1", str(row["id"]), {"page_ids": [PAGE_A]})
    await repo_query("DELETE notebook:n1")
    assert not await repo_query("SELECT * FROM connector_sync")
    assert not await repo_query("SELECT * FROM schedule WHERE kind = 'connector_sync'")


@pytest.mark.asyncio
async def test_delete_connector_and_missing_records(db):
    row = await service.create_connector("notion", "Work", {}, {"token": "tok"})
    await service.create_sync("notebook:n1", str(row["id"]), {"page_ids": [PAGE_A]})
    await service.delete_connector(str(row["id"]))
    assert not await repo_query("SELECT * FROM connector_sync")
    with pytest.raises(NotFoundError):
        await service.get_connector(str(row["id"]))
    with pytest.raises(NotFoundError):
        await service.get_connector("source:x")
    with pytest.raises(NotFoundError):
        await service.get_sync("connector_sync:missing")


@pytest.mark.asyncio
async def test_sync_limits_are_validated(db):
    row = await service.create_connector("notion", "Work", {}, {"token": "tok"})
    with pytest.raises(InvalidInputError):
        await service.create_sync(
            "notebook:n1", str(row["id"]), {"page_ids": [PAGE_A]}, interval_minutes=1
        )
    with pytest.raises(InvalidInputError):
        await service.create_sync(
            "notebook:n1", str(row["id"]), {"page_ids": [PAGE_A]}, max_items=0
        )
