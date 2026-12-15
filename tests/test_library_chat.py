"""Library chat: scope resolution, retrieval-built context, sessions, streaming."""

from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from open_notebook import library_chat as lc
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


# --- scope --------------------------------------------------------------------


@pytest.mark.parametrize(
    "scope",
    [
        {"kind": "notebooks"},
        {"kind": "tag"},
        {"kind": "tag", "tag": "  "},
        {"kind": "collection"},
        {"kind": "everything"},
    ],
)
def test_incomplete_scopes_are_rejected(scope):
    with pytest.raises(ValidationError):
        lc.LibraryScope(**scope)


@pytest.mark.asyncio
async def test_whole_library_is_none_and_an_unmatched_tag_is_empty(monkeypatch):
    monkeypatch.setattr(lc.organization, "ids_with_tag", AsyncMock(return_value=[]))

    assert await lc.resolve_scope(lc.LibraryScope()) is None
    # Not None: an empty scope must never widen to the whole library.
    assert await lc.resolve_scope(lc.LibraryScope(kind="tag", tag="unused")) == []


@pytest.mark.asyncio
async def test_notebook_and_collection_scopes_resolve_to_their_notebooks(monkeypatch):
    check = AsyncMock(side_effect=lambda ids: ids)
    monkeypatch.setattr(lc, "resolve_notebook_scope", check)
    monkeypatch.setattr(
        lc.organization,
        "notebooks_in_collection",
        AsyncMock(return_value=["notebook:c"]),
    )

    picked = lc.LibraryScope(kind="notebooks", notebook_ids=["notebook:a"] * 2)
    assert await lc.resolve_scope(picked) == ["notebook:a"]
    in_collection = lc.LibraryScope(kind="collection", collection_id="collection:x")
    assert await lc.resolve_scope(in_collection) == ["notebook:c"]


# --- retrieval ----------------------------------------------------------------


class Retrieval:
    """Stands in for search and the follow-up record reads."""

    def __init__(self, monkeypatch) -> None:
        self.vector: List[Dict[str, Any]] = []
        self.text: Dict[str, List[Dict[str, Any]]] = {}
        self.searched_scopes: List[Optional[List[str]]] = []
        self.embedding_model: Any = object()
        self.sources: List[Dict[str, Any]] = []
        self.notes: List[Dict[str, Any]] = []
        self.edges: Dict[str, List[Dict[str, Any]]] = {"reference": [], "artifact": []}

        async def vector_search(q, n, s, note, notebook_ids=None, **_):
            self.searched_scopes.append(notebook_ids)
            return self.vector

        async def text_search(q, n, s, note, notebook_ids=None):
            self.searched_scopes.append(notebook_ids)
            return self.text.get(q, [])

        async def repo_query(query, variables=None):
            if "FROM reference" in query:
                return self.edges["reference"]
            if "FROM artifact" in query:
                return self.edges["artifact"]
            if "FROM source WHERE" in query:
                return self.sources
            if "FROM note WHERE" in query:
                return self.notes
            if "SELECT VALUE source FROM $id" in query:
                return ["source:s1"]
            return []

        from open_notebook.ai import models

        monkeypatch.setattr(lc, "vector_search", vector_search)
        monkeypatch.setattr(lc, "text_search", text_search)
        monkeypatch.setattr(lc, "repo_query", repo_query)
        monkeypatch.setattr(
            models.model_manager,
            "get_embedding_model",
            AsyncMock(side_effect=lambda: self.embedding_model),
        )


@pytest.fixture
def retrieval(monkeypatch) -> Retrieval:
    return Retrieval(monkeypatch)


@pytest.mark.asyncio
async def test_context_holds_retrieved_passages_with_citable_ids(retrieval):
    retrieval.vector = [
        {
            "id": "source:s1",
            "parent_id": "source:s1",
            "title": "Paper",
            "content": "Chunk one.",
        },
        {
            "id": "source:s1",
            "parent_id": "source:s1",
            "title": "Paper",
            "content": "Chunk two.",
        },
        {
            "id": "note:n1",
            "parent_id": "note:n1",
            "title": "My note",
            "content": "note text",
        },
    ]
    retrieval.sources = [{"id": "source:s1", "title": "Paper", "text": "full text"}]
    retrieval.notes = [
        {"id": "note:n1", "title": "My note", "content": "The whole note."}
    ]
    retrieval.edges["reference"] = [
        {"in": "source:s1", "out": "notebook:a", "name": "Biology"},
        {"in": "source:s1", "out": "notebook:z", "name": "Out of scope"},
    ]
    retrieval.edges["artifact"] = [
        {"in": "note:n1", "out": "notebook:a", "name": "Biology"}
    ]
    scope = lc.LibraryScope(kind="notebooks", notebook_ids=["notebook:a"])
    lc_resolve = AsyncMock(return_value=["notebook:a"])

    import open_notebook.library_chat as module

    original = module.resolve_scope
    module.resolve_scope = lc_resolve  # type: ignore[assignment]
    try:
        context = await lc.build_library_context("What is in the paper?", scope)
    finally:
        module.resolve_scope = original  # type: ignore[assignment]

    (source,) = context["sources"]
    assert source["id"] == "source:s1"
    assert source["excerpts"] == ["Chunk one.", "Chunk two."]
    # Only notebooks inside the scope are named.
    assert source["notebooks"] == ["Biology"] and source["notebook_ids"] == [
        "notebook:a"
    ]
    (note,) = context["notes"]
    assert note["id"] == "note:n1" and note["content"] == "The whole note."
    # Every search was scoped.
    assert retrieval.searched_scopes and all(
        s == ["notebook:a"] for s in retrieval.searched_scopes
    )


@pytest.mark.asyncio
async def test_a_scope_that_matches_no_notebook_searches_nothing(
    retrieval, monkeypatch
):
    monkeypatch.setattr(lc.organization, "ids_with_tag", AsyncMock(return_value=[]))

    context = await lc.build_library_context(
        "anything", lc.LibraryScope(kind="tag", tag="unused")
    )

    assert context["sources"] == [] and context["notes"] == []
    assert retrieval.searched_scopes == []


@pytest.mark.asyncio
async def test_without_an_embedding_model_keywords_carry_the_search(retrieval):
    retrieval.embedding_model = None
    retrieval.text = {
        "mitochondria": [
            {"id": "source:s1", "parent_id": "source:s1", "title": "Cells"}
        ],
    }
    long_text = (
        ("filler " * 400)
        + "Mitochondria are the powerhouse of the cell."
        + (" tail" * 400)
    )
    retrieval.sources = [{"id": "source:s1", "title": "Cells", "text": long_text}]

    context = await lc.build_library_context(
        "What do mitochondria do?", lc.LibraryScope()
    )

    (source,) = context["sources"]
    (excerpt,) = source["excerpts"]
    # Text hits carry only a highlight, so the passage is cut from the source.
    assert "powerhouse" in excerpt and len(excerpt) <= lc.EXCERPT_CHARS + 2
    assert None in retrieval.searched_scopes  # whole library


@pytest.mark.asyncio
async def test_an_insight_hit_is_cited_under_its_source(retrieval):
    retrieval.vector = [
        {
            "id": "source_insight:i1",
            "parent_id": "source_insight:i1",
            "title": "summary",
            "content": "Insight text.",
        }
    ]
    retrieval.sources = [{"id": "source:s1", "title": "Paper", "text": ""}]

    context = await lc.build_library_context("question", lc.LibraryScope())

    assert [s["id"] for s in context["sources"]] == ["source:s1"]
    assert context["sources"][0]["excerpts"] == ["Insight text."]


@pytest.mark.asyncio
async def test_context_is_capped(retrieval):
    retrieval.vector = [
        {
            "id": f"source:s{i}",
            "parent_id": f"source:s{i}",
            "title": str(i),
            "content": "x" * 5000,
        }
        for i in range(40)
    ]
    retrieval.sources = [
        {"id": f"source:s{i}", "title": str(i), "text": ""} for i in range(40)
    ]

    context = await lc.build_library_context("question", lc.LibraryScope())

    assert len(context["sources"]) <= lc.MAX_ITEMS
    total = sum(len(e) for s in context["sources"] for e in s["excerpts"])
    assert total <= lc.CONTEXT_CHAR_BUDGET + lc.EXCERPT_CHARS


def test_keywords_skip_short_and_common_words():
    words = lc._keywords("What does the mitochondria do with glucose?")
    assert words == ["mitochondria", "glucose"]


# --- API ----------------------------------------------------------------------


def _session(scope: Optional[Dict[str, Any]] = None):
    session = MagicMock()
    session.id = "chat_session:lib"
    session.title = "Across biology"
    session.scope = scope
    session.created = session.updated = "2026-12-13T10:00:00Z"
    session.model_override = None
    session.save = AsyncMock()
    session.delete = AsyncMock()
    return session


def test_create_session_validates_the_scope_and_stores_it(client, monkeypatch):
    import api.routers.library_chat as router

    monkeypatch.setattr(router, "resolve_scope", AsyncMock(return_value=["notebook:a"]))
    saved = {}

    class _Session:
        def __init__(self, **kwargs):
            saved.update(kwargs)
            self.__dict__.update(
                kwargs, id="chat_session:new", created="c", updated="u"
            )

        async def save(self):
            saved["saved"] = True

    monkeypatch.setattr(router, "LibraryChatSession", _Session)

    response = client.post(
        "/api/library-chat/sessions",
        json={"scope": {"kind": "notebooks", "notebook_ids": ["notebook:a"]}},
    )

    assert response.status_code == 200
    assert response.json()["scope"]["kind"] == "notebooks"
    assert saved["saved"] and saved["scope"]["notebook_ids"] == ["notebook:a"]
    assert (
        client.post(
            "/api/library-chat/sessions", json={"scope": {"kind": "notebooks"}}
        ).status_code
        == 422
    )


def test_create_session_with_an_unknown_notebook_is_404(client, monkeypatch):
    import api.routers.library_chat as router

    monkeypatch.setattr(
        router,
        "resolve_scope",
        AsyncMock(side_effect=NotFoundError("Notebook not found")),
    )
    response = client.post(
        "/api/library-chat/sessions",
        json={"scope": {"kind": "notebooks", "notebook_ids": ["notebook:gone"]}},
    )
    assert response.status_code == 404


def test_a_notebook_chat_session_is_not_a_library_session(client, monkeypatch):
    import api.routers.library_chat as router

    monkeypatch.setattr(
        router.LibraryChatSession, "get", AsyncMock(return_value=_session(scope=None))
    )
    assert client.get("/api/library-chat/sessions/abc").status_code == 404
    assert client.delete("/api/library-chat/sessions/abc").status_code == 404


def test_stream_retrieves_context_from_the_scope_and_runs_the_chat_graph(
    client, monkeypatch
):
    import api.routers.library_chat as router

    session = _session(scope={"kind": "tag", "tag": "biology"})
    monkeypatch.setattr(
        router.LibraryChatSession, "get", AsyncMock(return_value=session)
    )
    build = AsyncMock(return_value={"sources": [{"id": "source:s1"}], "notes": []})
    monkeypatch.setattr(router, "build_library_context", build)
    seen: Dict[str, Any] = {}

    async def fake_stream(request, http_request, thread_id, sess, notebook, *rest):
        seen.update(
            context=request.context,
            message=request.message,
            thread=thread_id,
            notebook=notebook,
        )
        yield 'event: complete\ndata: {"ok": true}\n\n'

    # The turn itself runs through the notebook chat's stream (shared).
    import api.routers.chat as chat_router

    monkeypatch.setattr(chat_router, "_stream_execute_chat", fake_stream)

    response = client.post(
        "/api/library-chat/execute/stream",
        json={"session_id": "lib", "message": "What links these?"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: complete" in response.text
    assert seen["context"]["sources"] == [{"id": "source:s1"}]
    assert seen["thread"] == "chat_session:lib" and seen["notebook"] is None
    assert build.await_args is not None
    question, scope = build.await_args.args
    assert question == "What links these?" and scope.tag == "biology"


def test_stream_still_answers_when_the_scope_no_longer_exists(client, monkeypatch):
    import api.routers.library_chat as router

    session = _session(scope={"kind": "collection", "collection_id": "collection:gone"})
    monkeypatch.setattr(
        router.LibraryChatSession, "get", AsyncMock(return_value=session)
    )
    monkeypatch.setattr(
        router,
        "build_library_context",
        AsyncMock(side_effect=NotFoundError("Collection not found")),
    )
    seen: Dict[str, Any] = {}

    async def fake_stream(request, *args):
        seen["context"] = request.context
        yield "event: complete\ndata: {}\n\n"

    # The turn itself runs through the notebook chat's stream (shared).
    import api.routers.chat as chat_router

    monkeypatch.setattr(chat_router, "_stream_execute_chat", fake_stream)

    response = client.post(
        "/api/library-chat/execute/stream", json={"session_id": "lib", "message": "hi"}
    )
    assert response.status_code == 200
    assert seen["context"]["sources"] == [] and seen["context"]["notes"] == []


def test_the_model_is_not_shown_notebook_ids():
    """Shown a notebook id, a model brackets it like a citation."""
    from api.routers.library_chat import _for_model

    context: dict = {
        "sources": [
            {"id": "source:a", "notebooks": ["Energy"], "notebook_ids": ["notebook:n1"]}
        ],
        "notes": [
            {"id": "note:b", "notebooks": ["Energy"], "notebook_ids": ["notebook:n1"]}
        ],
        "scope": {"kind": "library"},
    }
    shown = _for_model(context)
    assert "notebook:n1" not in str(shown)
    assert shown["sources"][0]["notebooks"] == ["Energy"]
    assert context["sources"][0]["notebook_ids"] == [
        "notebook:n1"
    ]  # original untouched


def test_a_retrieved_chunk_is_not_cut_short():
    assert lc.EXCERPT_CHARS >= 2400
