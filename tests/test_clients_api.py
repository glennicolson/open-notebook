"""Client app endpoints (/api/clients/*) and the one-shot answer helper (ADR-041)."""

# Mocks and MCP results are loosely typed; a wrong shape fails the test anyway.
# mypy: disable-error-code="union-attr,index,attr-defined,arg-type,operator"

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.clients import activity, answering
from open_notebook.clients.answering import (
    Answer,
    Citation,
    extract_citations,
    numbered_answer,
    web_path_for,
)
from open_notebook.clients.capture import capture
from open_notebook.exceptions import InvalidInputError
from tests.memdb import memory_database

CONTEXT = {
    "sources": [
        {
            "id": "source:abc",
            "title": "Reef report",
            "notebooks": ["Marine"],
            "notebook_ids": ["notebook:m"],
            "excerpts": ["Corals bleach."],
        }
    ],
    "notes": [
        {
            "id": "note:n1",
            "title": "My note",
            "notebooks": [],
            "notebook_ids": [],
            "content": "x",
        }
    ],
}


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


class TestCitations:
    def test_extracts_known_items_in_order_once(self):
        cites = extract_citations(
            "A [note:n1]. B [source:abc]. Again [source:abc]. Made up [source:zzz].",
            CONTEXT,
        )
        assert [c.id for c in cites] == ["note:n1", "source:abc"]
        assert cites[1].title == "Reef report"
        assert cites[1].notebooks == [{"id": "notebook:m", "name": "Marine"}]
        assert cites[1].web_path == "/sources/source%3Aabc"

    def test_web_paths(self):
        assert web_path_for("notebook:x") == "/notebooks/notebook%3Ax"
        assert web_path_for("note:y", ["notebook:x"]) == "/notebooks/notebook%3Ax"
        assert web_path_for("note:y") == "/"

    def test_numbered_answer_keeps_ordinary_brackets(self):
        text = numbered_answer(
            "Yes [source:abc, note:n1]. See [docs](https://example.com) - [ ] todo [source:q].",
            ["source:abc", "note:n1"],
        )
        assert text == "Yes [1, 2]. See [docs](https://example.com) - [ ] todo."

    def test_context_for_model_drops_notebook_ids(self):
        stripped = answering.context_for_model(CONTEXT)
        assert "notebook_ids" not in stripped["sources"][0]
        assert stripped["sources"][0]["notebooks"] == ["Marine"]


@pytest.mark.asyncio
async def test_answer_question_one_model_call_no_session():
    class Reply:
        content = "<think>hm</think>Corals bleach [source:abc]."

    model = AsyncMock()
    model.ainvoke = AsyncMock(return_value=Reply())
    with (
        patch.object(
            answering, "build_library_context", AsyncMock(return_value=CONTEXT)
        ) as ctx,
        patch.object(
            answering, "provision_langchain_model", AsyncMock(return_value=model)
        ) as prov,
    ):
        result = await answering.answer_question(
            "Why?",
            ["notebook:m"],
            history=[{"role": "assistant", "content": "Earlier"}],
        )
    scope = ctx.await_args.args[1]
    assert scope.kind == "notebooks" and scope.notebook_ids == ["notebook:m"]
    assert prov.await_args.kwargs["feature"] == "clients"
    messages = model.ainvoke.await_args.args[0]
    assert [type(m).__name__ for m in messages] == [
        "SystemMessage",
        "AIMessage",
        "HumanMessage",
    ]
    assert "Reef report" in messages[0].content
    assert result.answer == "Corals bleach [source:abc]."
    assert [c.id for c in result.citations] == ["source:abc"]
    assert result.context_items == 2


@pytest.mark.asyncio
async def test_answer_question_rejects_empty_and_long_questions():
    with pytest.raises(InvalidInputError):
        await answering.answer_question("   ")
    with pytest.raises(InvalidInputError):
        await answering.answer_question("x" * (answering.MAX_QUESTION_CHARS + 1))


def test_ping(client):
    body = client.get("/api/clients/ping").json()
    assert body["ok"] is True and body["api_version"] == "1"


def test_ask_endpoint(client):
    answer = Answer(
        answer="A [source:abc].",
        citations=[
            Citation(
                ref="source:abc",
                kind="source",
                id="source:abc",
                title="T",
                web_path="/sources/source%3Aabc",
            )
        ],
        context_items=1,
    )
    with patch(
        "api.routers.clients.answer_question", AsyncMock(return_value=answer)
    ) as ask:
        response = client.post(
            "/api/clients/ask",
            json={
                "question": "Q?",
                "notebook_id": "notebook:a",
                "notebook_ids": ["notebook:b"],
            },
        )
    assert response.status_code == 200
    assert response.json()["citations"][0]["web_path"] == "/sources/source%3Aabc"
    assert ask.await_args.args == ("Q?", ["notebook:b", "notebook:a"])


def test_capture_endpoint_validates_and_queues(client):
    assert (
        client.post(
            "/api/clients/capture", json={"notebook_id": "notebook:a"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/clients/capture",
            json={
                "notebook_id": "notebook:a",
                "url": "https://example.com",
                "text": "both",
            },
        ).status_code
        == 422
    )
    with patch(
        "api.routers.clients.capture", AsyncMock(return_value="source:new")
    ) as cap:
        response = client.post(
            "/api/clients/capture",
            json={
                "notebook_id": "notebook:a",
                "text": "Selected words",
                "page_url": "https://example.com/p",
            },
        )
    assert response.status_code == 200
    assert response.json() == {
        "source_id": "source:new",
        "notebook_id": "notebook:a",
        "status": "queued",
        "web_path": "/sources/source%3Anew",
    }
    assert cap.await_args.kwargs["page_url"] == "https://example.com/p"


@pytest.mark.asyncio
async def test_capture_text_with_page_url_and_link_validation():
    async with memory_database() as db:
        await db.query(
            "CREATE notebook:a SET name = 'Inbox', description = '', archived = false;"
        )
        with patch(
            "open_notebook.clients.capture.ingest_source",
            AsyncMock(return_value="source:s"),
        ) as ingest:
            await capture(
                "notebook:a",
                text="Quote",
                title=" Title ",
                page_url="https://example.com/p",
            )
        assert (
            ingest.await_args.kwargs["content"]
            == "Quote\n\nCaptured from: https://example.com/p"
        )
        assert ingest.await_args.kwargs["title"] == "Title"
        with pytest.raises(InvalidInputError):
            await capture("notebook:a", text="Quote", page_url="javascript:alert(1)")
        with pytest.raises(InvalidInputError):
            await capture("source:a", url="https://example.com")
        with pytest.raises(InvalidInputError):
            await capture("notebook:a")


@pytest.mark.asyncio
async def test_activity_reports_finished_jobs_since():
    now = datetime.now(timezone.utc)
    async with memory_database() as db:
        await db.query(
            "CREATE notebook:nb SET name = 'N', description = '', archived = false;"
            "CREATE generated_artifact:a1 SET title = 'Briefing', notebook = notebook:nb,"
            " status = 'completed', updated = time::now();"
            "CREATE generated_artifact:a2 SET title = 'Queued', notebook = notebook:nb,"
            " status = 'queued', updated = time::now();"
        )
        events = await activity.finished_since(now - timedelta(minutes=1))
        later = await activity.finished_since(now + timedelta(minutes=1))
    assert [(e["kind"], e["title"], e["status"]) for e in events] == [
        ("artifact", "Briefing", "completed")
    ]
    assert events[0]["web_path"] == "/notebooks/notebook%3Anb"
    assert later == []


def test_parse_since_bounds_the_window():
    now = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
    assert activity.parse_since("2026-12-15T11:59:00Z", now) == now - timedelta(
        minutes=1
    )
    assert (
        activity.parse_since("2020-01-01T00:00:00Z", now) == now - activity.MAX_LOOKBACK
    )
    assert activity.parse_since("garbage", now) == now - timedelta(minutes=5)
    assert activity.parse_since(None, now) == now - timedelta(minutes=5)


def test_activity_endpoint(client):
    with patch(
        "api.routers.clients.activity.finished_since", AsyncMock(return_value=[])
    ):
        body = client.get("/api/clients/activity?since=2026-12-15T10:00:00Z").json()
    assert body["events"] == [] and body["now"].endswith("Z")
