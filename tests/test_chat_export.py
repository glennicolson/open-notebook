"""Chat export (open_notebook/chat/export.py, api/routers/chat_export.py)."""

import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.chat import export as ex
from open_notebook.chat.export import (
    ChatExportTooLargeError,
    ExportMessage,
    ExportSession,
    build_citation_index,
    build_export,
    content_disposition,
    export_filename,
    find_citations,
    render_json,
    render_markdown,
    render_pdf,
    to_export_messages,
    to_latin1,
)
from open_notebook.exceptions import NotFoundError

ANSWER = (
    "Lighthouses were lit with whale oil [source:light, note:visit]. "
    "Kerosene came later [source:light] and the web agrees [web:1]. "
    "An unknown one [note:gone]. Insight alias [insight:sum]."
)
META = {
    "passages": [
        {
            "ref_id": "source:light",
            "title": "Passage title",
            "content": "The lamp burned whale oil until 1902.",
            "score": 0.8312,
            "origin": "hybrid",
        },
        {
            "ref_id": "source:light",
            "title": "Passage title",
            "content": "A weaker passage.",
            "score": 0.2,
            "origin": "text",
        },
    ],
    "web": [
        {
            "ref_id": "web:1",
            "title": "Lighthouse history",
            "url": "https://example.com/lighthouses",
            "snippet": "A history of lighthouses.",
        }
    ],
    "thinking": "Check the sources first.",
    "route": {"model_id": "model:x", "model_name": "Test Model"},
}
TITLES = {
    "source:light": "Cape Verity",
    "note:visit": "Visit notes",
    "source_insight:sum": "Cape Verity – summary",
}


def _session(messages=None, **overrides) -> ExportSession:
    defaults = dict(
        id="chat_session:s1",
        title="Lights chat",
        kind="notebook",
        parent_id="notebook:nb",
        parent_name="Lights",
        created="2026-01-01T00:00:00",
        updated="2026-01-02T00:00:00",
    )
    defaults.update(overrides)
    session = ExportSession(**defaults)  # type: ignore[arg-type]
    session.messages = (
        messages
        if messages is not None
        else [
            ExportMessage("user", "When was it lit?"),
            ExportMessage("assistant", ANSWER, id="ai1", meta=dict(META)),
        ]
    )
    return session


# --- citation parsing and footnotes ------------------------------------------


def test_find_citations_groups_and_skips_code_and_links():
    text = (
        "A [source:a, note:b] B [source:source:a] `[note:c]`\n"
        "```\n[note:d]\n```\n[label](https://x.y) [not a cite] [source:a; web:2]"
    )
    found = [refs for _, _, refs in find_citations(text)]
    assert found == [["source:a", "note:b"], ["source:a"], ["source:a", "web:2"]]


def test_footnotes_number_in_order_and_reuse_numbers():
    session = _session()
    index = build_citation_index(session.messages, TITLES)
    assert index.numbers == {
        "source:light": 1,
        "note:visit": 2,
        "web:1": 3,
        "note:gone": 4,
        "source_insight:sum": 5,
    }
    md = render_markdown(session, index, "2026-12-15T00:00:00")
    assert "whale oil [^1][^2]." in md
    assert "came later [^1] and" in md  # the repeat keeps its number
    assert "agrees [^3]." in md
    assert "[source:light" not in md
    # One definition per footnote number.
    assert md.count("[^1]:") == 1
    assert (
        "[^1]: **Cape Verity** (`source:light`) — “The lamp burned whale oil "
        "until 1902.” (relevance 0.83)" in md
    )
    assert "[^2]: **Visit notes** (`note:visit`)" in md
    assert "[^3]: [Lighthouse history](https://example.com/lighthouses)" in md
    assert "[^4]: **note:gone** (not found)" in md
    assert "[^5]: **Cape Verity – summary**" in md


def test_citations_across_messages_share_numbers():
    messages = [
        ExportMessage("assistant", "First [note:visit]."),
        ExportMessage("user", "and? [source:light]"),  # user text is not cited
        ExportMessage("assistant", "Second [source:light][note:visit]."),
    ]
    index = build_citation_index(messages, TITLES)
    assert index.numbers == {"note:visit": 1, "source:light": 2}
    assert [c.number for c in index.per_message[2]] == [2, 1]
    md = render_markdown(_session(messages), index)
    assert "and? [source:light]" in md
    assert "Second [^2][^1]." in md


def test_markdown_header_thinking_and_model():
    session = _session()
    md = render_markdown(session, build_citation_index(session.messages, TITLES))
    assert md.startswith("# Lights chat\n")
    assert "- **Notebook:** Lights" in md
    assert "**You**" in md and "**Assistant**" in md
    assert "<details>\n<summary>Thinking</summary>" in md
    assert "Check the sources first." in md
    assert "_Model: Test Model_" in md


def test_unsafe_web_url_is_not_linked():
    messages = [
        ExportMessage(
            "assistant",
            "See [web:1].",
            meta={
                "web": [{"ref_id": "web:1", "title": "x", "url": "javascript:alert(1)"}]
            },
        )
    ]
    md = render_markdown(_session(messages), build_citation_index(messages, {}))
    assert "javascript:" not in md


# --- JSON ---------------------------------------------------------------------


def test_json_schema():
    session = _session()
    index = build_citation_index(session.messages, TITLES)
    data = json.loads(json.dumps(render_json(session, index, "2026-12-15T00:00:00")))
    assert data["format"] == "open-notebook-chat"
    assert data["version"] == 1
    assert data["exported_at"] == "2026-12-15T00:00:00"
    assert data["session"] == {
        "id": "chat_session:s1",
        "title": "Lights chat",
        "kind": "notebook",
        "parent": {"id": "notebook:nb", "type": "notebook", "name": "Lights"},
        "scope": None,
        "created": "2026-01-01T00:00:00",
        "updated": "2026-01-02T00:00:00",
        "message_count": 2,
    }
    user, ai = data["messages"]
    assert user == {
        "id": None,
        "role": "user",
        "content": "When was it lit?",
        "timestamp": None,
        "citations": [],
        "meta": {},
    }
    assert ai["role"] == "assistant"
    assert ai["content"] == ANSWER  # markers kept as stored
    assert ai["meta"]["route"]["model_name"] == "Test Model"
    first = ai["citations"][0]
    assert set(first) == {
        "number",
        "ref_id",
        "type",
        "title",
        "found",
        "url",
        "excerpt",
        "score",
    }
    assert first["ref_id"] == "source:light" and first["score"] == 0.83
    by_ref = {c["ref_id"]: c for c in ai["citations"]}
    assert by_ref["web:1"]["url"] == "https://example.com/lighthouses"
    assert by_ref["note:gone"]["found"] is False


def test_messages_from_langchain_state_drop_images_and_system():
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    raw = [
        SystemMessage(content="system prompt"),
        HumanMessage(
            content="look",
            additional_kwargs={
                "on_meta": {"images": [{"mime": "image/png", "data_url": "data:xx"}]}
            },
        ),
        AIMessage(content=[{"type": "text", "text": "Seen."}], additional_kwargs={}),
    ]
    messages = to_export_messages(raw)
    assert [(m.role, m.content) for m in messages] == [
        ("user", "look"),
        ("assistant", "Seen."),
    ]
    assert messages[0].meta == {"images": [{"mime": "image/png"}]}


# --- PDF ----------------------------------------------------------------------


def _pdf_text(data: bytes) -> str:
    pdfminer = pytest.importorskip("pdfminer.high_level")
    return pdfminer.extract_text(io.BytesIO(data))


def test_pdf_core_fonts_contains_footnotes():
    session = _session()
    index = build_citation_index(session.messages, TITLES)
    data = render_pdf(session, index, unicode_font=False, compress=False)
    assert data.startswith(b"%PDF")
    assert b"Cape Verity" in data
    assert b"The lamp burned whale oil until 1902." in data
    text = _pdf_text(data)
    assert "[1] Cape Verity (source:light)" in text
    assert "whale oil [1][2]." in text


def test_pdf_unicode_text_never_crashes(monkeypatch):
    messages = [
        ExportMessage("user", "日本語 — Ελληνικά — émigré 😀 **bold** `code`"),
        ExportMessage(
            "assistant",
            "# Titre\n\n- point *un*\n  1. sous-point\n\n```\ncode […]\n```\n\n"
            "> cité\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n"
            + "x" * 300
            + " [note:visit]",
        ),
    ]
    session = _session(messages, title="Ünïcödé 日本")
    index = build_citation_index(messages, TITLES)
    # Whatever font this machine has (or none): never raises.
    assert render_pdf(session, index).startswith(b"%PDF")
    # Core fonts: characters outside latin-1 are replaced.
    data = render_pdf(session, index, unicode_font=False, compress=False)
    assert data.startswith(b"%PDF")
    assert "Visit notes" in _pdf_text(data)
    # A configured font that does not exist falls back cleanly.
    monkeypatch.setenv(ex.FONT_ENV, "/nonexistent/font.ttf")
    monkeypatch.setattr(ex, "_FONT_CANDIDATES", [])
    monkeypatch.setattr(ex, "_matplotlib_font", lambda: None)
    assert render_pdf(session, index).startswith(b"%PDF")


def test_pdf_unicode_font_when_available():
    if not ex.find_unicode_font():
        pytest.skip("no Unicode TTF on this machine")
    messages = [ExportMessage("assistant", "Grüße 日本語 [note:visit]")]
    data = render_pdf(_session(messages), build_citation_index(messages, TITLES))
    text = _pdf_text(data)
    assert "Grüße" in text
    assert "[1] Visit notes" in text


def test_to_latin1():
    assert to_latin1("“a” – b… 日") == '"a" - b... ?'
    assert to_latin1("é") == "é"


# --- size limits, filenames ---------------------------------------------------


@pytest.mark.asyncio
async def test_size_limits(monkeypatch):
    monkeypatch.setattr(ex, "lookup_titles", AsyncMock(return_value={}))
    monkeypatch.setattr(ex, "MAX_EXPORT_MESSAGES", 1)
    with pytest.raises(ChatExportTooLargeError):
        await build_export(_session(), "markdown")
    monkeypatch.setattr(ex, "MAX_EXPORT_MESSAGES", 10)
    monkeypatch.setattr(ex, "MAX_EXPORT_CHARS", 20)
    with pytest.raises(ChatExportTooLargeError):
        await build_export(_session(), "json")


def test_filenames():
    assert export_filename('a/b: "c"?', "markdown") == "a b c.md"
    assert export_filename("   ", "pdf") == "chat.pdf"
    header = content_disposition("Grüße 日本.pdf")
    assert header.startswith('attachment; filename="Grue.pdf"') or header.startswith(
        'attachment; filename="Gruse.pdf"'
    )
    assert "filename*=UTF-8''Gr%C3%BC%C3%9Fe%20%E6%97%A5%E6%9C%AC.pdf" in header


# --- loading from the database --------------------------------------------------


@pytest.mark.asyncio
async def test_load_and_export_from_memory_database():
    from langchain_core.messages import AIMessage, HumanMessage
    from langchain_core.runnables import RunnableConfig

    from open_notebook.graphs.chat import NODE_NAME
    from open_notebook.graphs.chat import graph as chat_graph
    from tests.memdb import memory_database

    async with memory_database() as db:
        await db.query(
            """
            CREATE notebook:nb SET name = 'Lights', description = '';
            CREATE source:light SET title = 'Cape Verity';
            CREATE source_insight:sum SET source = source:light,
                insight_type = 'summary', content = 'A summary.';
            CREATE note:visit SET title = 'Visit notes', content = 'Spring.';
            CREATE chat_session:s1 SET title = 'Lights chat';
            RELATE chat_session:s1->refers_to->notebook:nb;
            CREATE chat_session:src SET title = 'Source chat';
            RELATE chat_session:src->refers_to->source:light;
            CREATE chat_session:lib SET title = 'Library',
                scope = {kind: 'notebooks', notebook_ids: ['notebook:nb']};
            """
        )
        assert await ex.lookup_titles(
            ["source:light", "note:visit", "source_insight:sum", "note:gone", "web:1"]
        ) == {
            "source:light": "Cape Verity",
            "note:visit": "Visit notes",
            "source_insight:sum": "Cape Verity – summary",
        }

        await chat_graph.aupdate_state(
            RunnableConfig(configurable={"thread_id": "chat_session:s1"}),
            {
                "messages": [
                    HumanMessage(content="When?", id="h1"),
                    AIMessage(
                        content=ANSWER, id="a1", additional_kwargs={"on_meta": META}
                    ),
                ]
            },
            as_node=NODE_NAME,
        )

        session = await ex.load_chat_session("s1")
        assert session.kind == "notebook"
        assert session.parent_name == "Lights"
        assert [m.role for m in session.messages] == ["user", "assistant"]
        assert session.messages[1].meta["route"]["model_name"] == "Test Model"

        md = (await ex.export_chat("chat_session:s1", "markdown")).content.decode()
        assert "[^1]: **Cape Verity**" in md
        assert "[^5]: **Cape Verity – summary**" in md

        source_session = await ex.load_chat_session("src")
        assert source_session.kind == "source"
        assert source_session.parent_name == "Cape Verity"
        assert source_session.messages == []

        library = await ex.load_chat_session("lib")
        assert library.kind == "library"
        assert library.scope_label == "Notebooks: Lights"

        with pytest.raises(NotFoundError):
            await ex.load_chat_session("missing")


# --- router -------------------------------------------------------------------


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.fixture
def patched_loader(monkeypatch):
    async def load(session_id):
        if session_id.endswith("missing"):
            raise NotFoundError("Chat session not found")
        return _session(title="Lights: chat ✨")

    monkeypatch.setattr(ex, "load_chat_session", load)
    monkeypatch.setattr(ex, "lookup_titles", AsyncMock(return_value=TITLES))
    # The permission check reads the session's notebook (tested elsewhere).
    import api.routers.chat_export as router_module

    monkeypatch.setattr(
        router_module, "require_chat_session", AsyncMock(return_value={})
    )


@pytest.mark.parametrize(
    "fmt, media_type, ext",
    [
        ("markdown", "text/markdown", "md"),
        ("json", "application/json", "json"),
        ("pdf", "application/pdf", "pdf"),
    ],
)
def test_router_formats(client, patched_loader, fmt, media_type, ext):
    response = client.get(f"/api/chat/sessions/chat_session:s1/export?format={fmt}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(media_type)
    disposition = response.headers["content-disposition"]
    assert disposition.startswith(f'attachment; filename="Lights chat.{ext}"')
    assert "filename*=UTF-8''Lights%20chat%20%E2%9C%A8." + ext in disposition
    if fmt == "pdf":
        assert response.content.startswith(b"%PDF")
    elif fmt == "json":
        assert response.json()["format"] == "open-notebook-chat"
    else:
        assert "[^1]:" in response.text


def test_router_default_format_is_markdown(client, patched_loader):
    response = client.get("/api/chat/sessions/s1/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")


def test_router_unknown_session_is_404(client, patched_loader):
    response = client.get("/api/chat/sessions/missing/export?format=json")
    assert response.status_code == 404


def test_router_rejects_unknown_format(client, patched_loader):
    response = client.get("/api/chat/sessions/s1/export?format=docx")
    assert response.status_code == 422


def test_router_too_large_is_400(client, patched_loader, monkeypatch):
    monkeypatch.setattr(ex, "MAX_EXPORT_MESSAGES", 1)
    response = client.get("/api/chat/sessions/s1/export")
    assert response.status_code == 400
    assert "limited" in response.json()["detail"]


def test_read_thread_messages_picks_the_graph(monkeypatch):
    calls = []

    def fake_graph(name):
        async def aget_state(config):
            calls.append((name, config["configurable"]["thread_id"]))
            return SimpleNamespace(values={"messages": []})

        return SimpleNamespace(aget_state=aget_state)

    import open_notebook.graphs.chat as chat_mod
    import open_notebook.graphs.source_chat as source_mod

    with (
        patch.object(chat_mod, "graph", fake_graph("chat")),
        patch.object(source_mod, "source_chat_graph", fake_graph("source")),
    ):
        import asyncio

        asyncio.run(ex._read_thread_messages("chat_session:a", "source"))
        asyncio.run(ex._read_thread_messages("chat_session:b", "library"))
    assert calls == [("source", "chat_session:a"), ("chat", "chat_session:b")]
