"""Citations in library chat answers can be verified (ADR-019).

Library chat and citation verification arrived separately. A library chat
retrieves excerpts per question and keeps no context, the verifier was only
given the notebook-chat and source-chat contexts, and the library chat page
never asked: answers across notebooks showed bare citation numbers with no
verification mark and no passage to open.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from open_notebook import library_chat
from open_notebook.citations.verifier import verify_answer_sync

FULL_TEXT = (
    "The orchard was planted in 1911 on the south slope. "
    "It grows forty apple varieties, most of them for cider. "
    "The cider press runs every October."
)
EXCERPT = "It grows forty apple varieties, most of them for cider."


def history(*pairs):
    messages = []
    for question, answer in pairs:
        messages += [HumanMessage(content=question), AIMessage(content=answer)]
    return messages


def test_the_question_is_the_one_the_answer_replied_to():
    messages = history(("How old?", "Planted in 1911."), ("How many?", "Forty."))
    assert library_chat.question_for_answer(messages, " Forty.\n") == "How many?"
    assert library_chat.question_for_answer(messages, "Planted in 1911.") == "How old?"
    assert library_chat.question_for_answer(messages, "Never said") is None
    # The same answer given twice belongs to the latest question.
    twice = history(("First?", "Same."), ("Second?", "Same."))
    assert library_chat.question_for_answer(twice, "Same.") == "Second?"


@pytest.mark.asyncio
async def test_excerpts_are_placed_in_their_source(monkeypatch):
    monkeypatch.setattr(
        library_chat,
        "repo_query",
        AsyncMock(return_value=[{"id": "source:orchard", "full_text": FULL_TEXT}]),
    )
    context = {
        "sources": [
            {"id": "source:orchard", "title": "Orchard", "excerpts": [EXCERPT]}
        ],
        "notes": [{"id": "note:n1", "title": "Visit", "content": "We went in May."}],
    }

    ledger = await library_chat.ledger_from_library_context(context)

    record = ledger.get("source:orchard")
    note = ledger.get("note:n1")
    assert record is not None and note is not None
    start = FULL_TEXT.index(EXCERPT)
    # Offsets point into the stored source, so the viewer can highlight them;
    # only the excerpt counts as supplied, not the whole text.
    assert record.text == FULL_TEXT and record.located is True
    assert record.segments == [(start, start + len(EXCERPT))]
    assert note.text == "We went in May."

    answer = "The orchard grows forty apple varieties [source:orchard]."
    (citation,) = verify_answer_sync(answer, ledger).citations()
    assert citation.status == "supported" and citation.match is not None
    assert citation.match.located is True
    assert citation.match.text in EXCERPT
    assert FULL_TEXT[citation.match.char_start : citation.match.char_end] == (
        citation.match.text
    )

    # A claim about text the model never saw is not supported by it.
    (other,) = verify_answer_sync(
        "It was planted in 1911 on the south slope [source:orchard].", ledger
    ).citations()
    assert other.status != "supported"


@pytest.mark.asyncio
async def test_an_excerpt_that_cannot_be_placed_is_still_checked(monkeypatch):
    monkeypatch.setattr(
        library_chat,
        "repo_query",
        AsyncMock(return_value=[{"id": "source:orchard", "full_text": "Rewritten."}]),
    )
    ledger = await library_chat.ledger_from_library_context(
        {
            "sources": [
                {"id": "source:orchard", "title": "Orchard", "excerpts": [EXCERPT]}
            ]
        }
    )
    record = ledger.get("source:orchard")
    assert record is not None
    assert record.text == EXCERPT and record.located is False


@pytest.fixture
def session(monkeypatch):
    """A library chat session with one exchange, and its retrieval."""
    from open_notebook.graphs import chat

    state = SimpleNamespace(
        values={"messages": history(("How many varieties?", "Forty [source:orchard].")),}
    )  # fmt: skip
    monkeypatch.setattr(chat.graph, "aget_state", AsyncMock(return_value=state))
    scope = {"kind": "notebooks", "notebook_ids": ["notebook:a", "notebook:b"]}
    built = AsyncMock(
        return_value={
            "sources": [
                {"id": "source:orchard", "title": "Orchard", "excerpts": [EXCERPT]}
            ],
            "notes": [],
        }
    )
    monkeypatch.setattr(library_chat, "build_library_context", built)

    async def repo_query(query, variables=None):
        if "SELECT VALUE scope" in query:
            return [scope] if str(variables["id"]) == "chat_session:lib" else [None]
        return [{"id": "source:orchard", "full_text": FULL_TEXT}]

    monkeypatch.setattr(library_chat, "repo_query", repo_query)
    return built


@pytest.mark.asyncio
async def test_the_ledger_is_rebuilt_from_the_sessions_scope(session):
    ledger = await library_chat.ledger_for_library_answer(
        "chat_session:lib", "Forty [source:orchard]."
    )
    assert ledger is not None and "source:orchard" in ledger
    question, scope = session.await_args.args
    assert question == "How many varieties?"
    assert scope.kind == "notebooks" and scope.notebook_ids == [
        "notebook:a",
        "notebook:b",
    ]


@pytest.mark.asyncio
async def test_other_sessions_and_unknown_answers_get_no_library_ledger(session):
    # A notebook chat session has no scope.
    assert (
        await library_chat.ledger_for_library_answer(
            "chat_session:notebook", "Forty [source:orchard]."
        )
        is None
    )
    assert (
        await library_chat.ledger_for_library_answer("chat_session:lib", "Made up.")
        is None
    )
    session.assert_not_awaited()


@pytest.mark.asyncio
async def test_verify_endpoint_checks_a_library_answer_against_its_retrieval(
    monkeypatch,
):
    """The whole path, on a real (in-memory) database: only the session id is
    sent, as the library chat page does."""
    import httpx

    from open_notebook.domain.citation import CitationSettings
    from open_notebook.graphs import chat
    from tests.memdb import memory_database

    answer = "The orchard grows forty apple varieties [source:orchard]."
    state = SimpleNamespace(values={"messages": history(("How many?", answer))})
    monkeypatch.setattr(chat.graph, "aget_state", AsyncMock(return_value=state))
    monkeypatch.setattr(
        library_chat,
        "build_library_context",
        AsyncMock(
            return_value={
                "sources": [
                    {"id": "source:orchard", "title": "Orchard", "excerpts": [EXCERPT]}
                ],
                "notes": [],
            }
        ),
    )
    monkeypatch.setattr(
        "open_notebook.ai.models.model_manager.get_embedding_model",
        AsyncMock(return_value=None),
    )
    CitationSettings.clear_instance()
    async with memory_database() as db:
        await db.query(
            """
            CREATE notebook:b SET name = 'Orchards', description = '';
            CREATE source:orchard SET title = 'Orchard', full_text = $text;
            RELATE source:orchard->reference->notebook:b;
            CREATE chat_session:lib SET title = 'Library chat',
                scope = { kind: 'notebooks', notebook_ids: ['notebook:b'] };
            CREATE chat_session:plain SET title = 'Notebook chat';
            """,
            {"text": FULL_TEXT},
        )
        from api.main import app

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            library = await http.post(
                "/api/citations/verify",
                json={"answer": answer, "session_id": "chat_session:lib"},
            )
            plain = await http.post(
                "/api/citations/verify",
                json={"answer": answer, "session_id": "chat_session:plain"},
            )
            stored = await http.get(
                "/api/citations/verifications",
                params={"session_id": "chat_session:lib"},
            )
    CitationSettings.clear_instance()

    assert library.status_code == 200, library.text
    (citation,) = [c for s in library.json()["sentences"] for c in s["citations"]]
    assert citation["status"] == "supported" and citation["in_context"] is True
    start = FULL_TEXT.index(EXCERPT)
    assert start <= citation["match"]["char_start"] < citation["match"]["char_end"]
    assert citation["match"]["char_end"] <= start + len(EXCERPT)
    assert library.json()["summary"]["supported"] == 1
    assert len(stored.json()) == 1

    # Without a library scope the old behaviour holds: the record is loaded
    # from the database and marked as not having been in context.
    (other,) = [c for s in plain.json()["sentences"] for c in s["citations"]]
    assert other["in_context"] is False
