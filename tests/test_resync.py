"""Re-sync of changed sources: diffs, stale citations, checks per origin."""

import socket
from typing import Any, Dict, List, Tuple

import httpx
import pytest
import pytest_asyncio

from open_notebook import resync
from open_notebook.chunk_search import chunk_text_search, normalize_chunk_types
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError
from tests.memdb import memory_database

OLD = "Line one\nLine two\nLine three\n"


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    def fake(host, *args, **kwargs):
        ip = "10.0.0.9" if str(host).endswith(".internal") else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


@pytest_asyncio.fixture
async def db():
    async with memory_database() as database:
        await repo_query("CREATE notebook:n1 SET name = 'N', description = ''")
        yield database


async def make_source(
    key: str, text: str = OLD, origin: Any = None, **fields: Any
) -> str:
    await repo_query(
        f"CREATE source:{key} SET title = 'S', full_text = $text, origin = $origin",
        {"text": text, "origin": origin},
    )
    if fields:
        await repo_query(
            "UPDATE $id MERGE $fields",
            {"id": ensure_record_id(f"source:{key}"), "fields": fields},
        )
    await repo_query(f"RELATE source:{key}->reference->notebook:n1")
    return f"source:{key}"


async def source_row(source_id: str) -> Dict[str, Any]:
    rows = await repo_query("SELECT * FROM $id", {"id": ensure_record_id(source_id)})
    return rows[0]


def fake_extract(text: str, calls: List[Dict[str, Any]]):
    async def extract(state: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        calls.append(state)
        return text, {}

    return extract


def test_changed_ranges_are_old_text_offsets():
    new = "Line one\nLine 2\nLine three\nLine four\n"
    ranges = resync.changed_ranges(OLD, new)
    assert ranges[0] == [9, 18]  # "Line two\n"
    assert ranges[1] == [len(OLD), len(OLD)]  # insertion at the end
    assert resync.changed_ranges(OLD, OLD) == []


def test_origin_of():
    assert resync.origin_of({"origin": {"kind": "folder"}}) == {"kind": "folder"}
    assert resync.origin_of({"origin": {"kind": "paste"}}) is None
    assert resync.origin_of({"asset": {"url": "https://x.example"}}) == {
        "kind": "url",
        "url": "https://x.example",
    }
    assert resync.origin_of({"asset": {"file_path": "/x"}}) is None


@pytest.mark.asyncio
async def test_apply_new_text_keeps_id_and_flags_stale_citations(db):
    source_id = await make_source("s1")
    await repo_query(
        "CREATE citation_verification:c1 SET result = $result",
        {
            "result": {
                "citations": [
                    {"passage": "source:s1#9-17", "verdict": "supported"},
                    {"passage": "source:s1#0-8", "verdict": "supported"},
                    {"passage": "source:other#9-17"},
                ]
            }
        },
    )
    changed = await resync.apply_new_text(source_id, "Line one\nLine 2\nLine three\n")
    assert changed is True
    row = await source_row(source_id)
    assert row["full_text"].startswith("Line one\nLine 2")
    assert row["content_hash"] and row["check_status"] == "updated"
    verification = (await repo_query("SELECT * FROM citation_verification:c1"))[0]
    assert verification["stale_passages"] == ["source:s1#9-17"]
    changes = await resync.list_changes(source_id)
    assert changes[0]["changed_ranges"] == [[9, 18]]

    # The same text again: nothing changes, nothing recorded.
    assert (
        await resync.apply_new_text(source_id, "Line one\nLine 2\nLine three\n")
        is False
    )
    assert len(await resync.list_changes(source_id)) == 1
    with pytest.raises(InvalidInputError):
        await resync.apply_new_text(source_id, "   ")


@pytest.mark.asyncio
async def test_url_check_uses_conditional_get(db):
    source_id = await make_source(
        "u1",
        origin={"kind": "url", "url": "https://news.example.org/a"},
        remote_etag='"v1"',
    )
    seen: List[httpx.Request] = []

    def not_modified(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(304)

    calls: List[Dict[str, Any]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(not_modified)) as c:
        result = await resync.check_source(
            source_id, client=c, extract=fake_extract("x", calls)
        )
    assert result == {"status": "unchanged"}
    assert seen[0].headers["if-none-match"] == '"v1"'
    assert calls == []
    assert (await source_row(source_id))["check_status"] == "unchanged"


@pytest.mark.asyncio
async def test_url_check_updates_changed_page(db):
    source_id = await make_source(
        "u2", origin={"kind": "url", "url": "https://news.example.org/b"}
    )

    def page(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text="<html>new</html>",
            headers={"etag": '"v2"', "content-type": "text/html"},
        )

    calls: List[Dict[str, Any]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(page)) as c:
        result = await resync.check_source(
            source_id, client=c, extract=fake_extract("Brand new text", calls)
        )
        assert result == {"status": "updated"}
        row = await source_row(source_id)
        assert row["full_text"] == "Brand new text" and row["remote_etag"] == '"v2"'
        # Same bytes next time: no extraction at all.
        again = await resync.check_source(
            source_id, client=c, extract=fake_extract("ignored", calls)
        )
    assert again == {"status": "unchanged"}
    assert len(calls) == 1 and calls[0] == {"url": "https://news.example.org/b"}


@pytest.mark.asyncio
async def test_public_only_origin_refuses_private_redirect(db):
    source_id = await make_source(
        "u3",
        origin={
            "kind": "feed",
            "url": "https://feed.example.org/item",
            "public_only": True,
        },
    )

    def redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://router.internal/"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(redirect)) as c:
        result = await resync.check_source(
            source_id, client=c, extract=fake_extract("x", [])
        )
    assert result["status"] == "error"
    assert (await source_row(source_id))["check_status"] == "error"


@pytest.mark.asyncio
async def test_crawled_page_is_read_like_the_crawl(db):
    source_id = await make_source(
        "u4",
        origin={"kind": "url", "url": "https://docs.example.org/p", "crawled": True},
    )
    html = (
        "<html><head><title>Docs</title></head><body><article><p>"
        + "Fresh documentation text. " * 30
        + "</p></article></body></html>"
    )

    def page(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    calls: List[Dict[str, Any]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(page)) as c:
        result = await resync.check_source(
            source_id, client=c, extract=fake_extract("unused", calls)
        )
    assert result["status"] == "updated" and calls == []
    text = (await source_row(source_id))["full_text"]
    assert text.startswith("# Docs") and "Fresh documentation text." in text


@pytest.mark.asyncio
async def test_uploaded_and_orphaned_sources(db):
    uploaded = await make_source("f1")
    assert await resync.check_source(uploaded) == {"status": "not_supported"}
    orphan = await make_source(
        "f2",
        origin={"kind": "folder", "watcher": "watcher:gone", "external_id": "a.md"},
    )
    result = await resync.check_source(orphan)
    assert result["status"] == "orphaned"


@pytest.mark.asyncio
async def test_folder_source_rechecks_the_file(db, tmp_path, monkeypatch):
    root = tmp_path / "watched"
    root.mkdir()
    (root / "a.md").write_text("Version one")
    monkeypatch.setenv("OPEN_NOTEBOOK_WATCH_DIRS", str(tmp_path))
    monkeypatch.setattr(
        "open_notebook.watchers.folder.UPLOADS_FOLDER", str(tmp_path / "uploads")
    )
    await repo_query(
        "CREATE watcher:w1 SET notebook = notebook:n1, kind = 'folder', name = 'W', "
        "config = $config",
        {"config": {"path": str(root)}},
    )
    source_id = await make_source(
        "f3",
        text="Version one",
        origin={"kind": "folder", "watcher": "watcher:w1", "external_id": "a.md"},
    )
    calls: List[Dict[str, Any]] = []
    first = await resync.check_source(
        source_id, extract=fake_extract("Version one", calls)
    )
    assert first == {"status": "unchanged"}
    second = await resync.check_source(
        source_id, extract=fake_extract("Version one", calls)
    )
    assert second == {"status": "unchanged"} and len(calls) == 1
    (root / "a.md").write_text("Version two")
    third = await resync.check_source(
        source_id, extract=fake_extract("Version two", calls)
    )
    assert third == {"status": "updated"}
    (root / "a.md").unlink()
    assert (await resync.check_source(source_id))["status"] == "missing"


@pytest.mark.asyncio
async def test_policy_schedules_and_notebook_run(db):
    assert (await resync.get_policy("notebook:n1"))["policy"] == "off"
    policy = await resync.set_policy("notebook:n1", "weekly")
    assert policy["policy"] == "weekly" and policy["next_run_at"]
    schedules = await repo_query("SELECT * FROM schedule WHERE kind = 'resync'")
    assert schedules[0]["target"] == "notebook:n1"
    await resync.set_policy("notebook:n1", "off")
    assert not await repo_query("SELECT * FROM schedule WHERE kind = 'resync'")
    with pytest.raises(InvalidInputError):
        await resync.set_policy("notebook:n1", "hourly")

    await make_source("n1")
    await make_source("n2", origin={"kind": "url", "url": "https://news.example.org/c"})

    def page(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text="changed", headers={"content-type": "text/html"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(page)) as c:
        counts = await resync.resync_notebook(
            "notebook:n1", client=c, extract=fake_extract("All new", [])
        )
    assert counts == {"checked": 1, "updated": 1, "errors": 0}


@pytest.mark.asyncio
async def test_deleting_a_notebook_removes_its_resync_schedule(db):
    await resync.set_policy("notebook:n1", "daily")
    await repo_query("DELETE notebook:n1")
    assert not await repo_query("SELECT * FROM schedule WHERE kind = 'resync'")


# --- chunk types -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chunk_search_filters_by_type(db):
    await make_source("c1")
    await repo_query(
        "CREATE source_embedding SET source = source:c1, order = 0, "
        "content = 'revenue table by year', embedding = [1.0, 0.0], chunk_type = 'table'"
    )
    await repo_query(
        "CREATE source_embedding SET source = source:c1, order = 1, "
        "content = 'revenue grew in the text', embedding = [0.9, 0.1]"
    )
    tables = await repo_query(
        "SELECT * FROM fn::chunk_search([1.0, 0.0], 5, ['table'], 0.1, NONE)"
    )
    assert [row["chunk_type"] for row in tables] == ["table"]
    texts = await repo_query(
        "SELECT * FROM fn::chunk_search([1.0, 0.0], 5, ['text'], 0.1, [notebook:n1])"
    )
    assert [row["chunk_type"] for row in texts] == ["text"]
    found = await chunk_text_search("revenue", 5, ["table"])
    assert [row["chunk_type"] for row in found] == ["table"]
    scoped = await chunk_text_search("revenue", 5, ["text"], ["notebook:n1"])
    assert [row["chunk_type"] for row in scoped] == ["text"]


def test_normalize_chunk_types():
    assert normalize_chunk_types(None) == ["text", "table", "figure"]
    assert normalize_chunk_types(["Table", "table"]) == ["table"]
    with pytest.raises(InvalidInputError):
        normalize_chunk_types(["video"])
