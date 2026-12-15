"""Chat turns (ADR-031): background completion, regenerate / edit and resend,
reasoning trace and per-answer metadata."""

import asyncio
import json
import sqlite3
from typing import Any, AsyncIterator, Awaitable, Callable
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from api.routers import _chat_turns
from api.routers._chat_shared import extract_chat_messages
from api.routers._sse import ThinkingFilter, sse
from open_notebook.chat.pipeline import PreparedTurn
from open_notebook.graphs.chat import META_KEY, extract_reasoning
from open_notebook.utils.checkpointing import HybridSqliteSaver

# --- background turns ----------------------------------------------------------


def _frames_until_stopped(
    count: int, gate: asyncio.Event
) -> Callable[[Callable[[], Awaitable[bool]]], AsyncIterator[str]]:
    async def frames(is_stopped: Callable[[], Awaitable[bool]]) -> AsyncIterator[str]:
        yield sse({"type": "user_message", "content": "q"})
        for index in range(count):
            await gate.wait()
            if await is_stopped():
                yield sse({"type": "complete", "content": "partial", "stopped": True})
                return
            yield sse({"type": "token", "content": f"t{index} "})
        yield sse({"type": "complete", "content": "done"})

    return frames


@pytest.mark.asyncio
async def test_a_turn_keeps_running_without_a_listener_and_replays_on_resume():
    gate = asyncio.Event()
    session = f"chat_session:{uuid4()}"
    turn = _chat_turns.start_turn(session, "q", _frames_until_stopped(3, gate))
    assert _chat_turns.is_generating(session)
    # Nobody subscribes (the user left the page); the turn still finishes.
    gate.set()
    assert turn.task is not None
    await turn.task
    assert not _chat_turns.is_generating(session)
    assert _chat_turns.partial_answer(turn) == "done"

    # A client coming back gets every frame, then the stream ends.
    frames = [f async for f in _chat_turns.subscribe(turn)]
    kinds = [json.loads(f[6:])["type"] for f in frames]
    assert kinds == ["user_message", "token", "token", "token", "complete"]
    # ... or only the frames it has not seen.
    later = [f async for f in _chat_turns.subscribe(turn, from_frame=4)]
    assert len(later) == 1


@pytest.mark.asyncio
async def test_a_live_subscriber_follows_new_frames():
    gate = asyncio.Event()
    turn = _chat_turns.start_turn(
        f"chat_session:{uuid4()}", "q", _frames_until_stopped(2, gate)
    )
    received: list = []

    async def listen() -> None:
        async for frame in _chat_turns.subscribe(turn):
            received.append(json.loads(frame[6:])["type"])

    listener = asyncio.create_task(listen())
    await asyncio.sleep(0.01)
    gate.set()
    await asyncio.wait_for(listener, timeout=2)
    assert received == ["user_message", "token", "token", "complete"]


@pytest.mark.asyncio
async def test_stop_is_explicit_and_reaches_the_turn():
    gate = asyncio.Event()
    session = f"chat_session:{uuid4()}"
    turn = _chat_turns.start_turn(session, "q", _frames_until_stopped(5, gate))
    assert _chat_turns.request_stop(session) is True
    gate.set()
    assert turn.task is not None
    await turn.task
    last = json.loads(turn.frames[-1][6:])
    assert last == {"type": "complete", "content": "partial", "stopped": True}
    # Nothing running any more.
    assert _chat_turns.request_stop(session) is False
    assert _chat_turns.request_stop("chat_session:never") is False


# --- reasoning trace -------------------------------------------------------------


def test_thinking_filter_hands_over_the_reasoning_it_strips():
    f = ThinkingFilter()
    answer, thinking = "", ""
    for chunk in ["<thi", "nk>weigh ", "both</th", "ink>The answer"]:
        answer += f.feed(chunk)
        thinking += f.take_thinking()
    answer += f.flush()
    assert answer == "The answer" and thinking == "weigh both"


def test_reasoning_outside_the_text_is_collected():
    message = AIMessage(
        content=[
            {"type": "thinking", "thinking": "block reasoning"},
            {"type": "text", "text": "answer"},
        ],
        additional_kwargs={"reasoning_content": "side reasoning"},
    )
    assert extract_reasoning(message) == "side reasoning\n\nblock reasoning"
    assert extract_reasoning(AIMessage(content="plain")) == ""


# --- messages out ------------------------------------------------------------------


def test_messages_carry_meta_and_images():
    question = HumanMessage(
        content=[
            {"type": "text", "text": "what is this?"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
        ],
        id="h1",
    )
    answer = AIMessage(
        content="a cat",
        id="a1",
        additional_kwargs={META_KEY: {"thinking": "looks furry", "passages": []}},
    )
    out = extract_chat_messages([question, answer])
    assert out[0].content == "what is this?"
    assert out[0].meta == {"images": [{"data_url": "data:image/png;base64,AAAA"}]}
    assert out[1].meta is not None and out[1].meta["thinking"] == "looks furry"


# --- the real graph through the buffered route ------------------------------------


@pytest.fixture
def real_graph(monkeypatch):
    import api.routers.chat as chat_router
    import open_notebook.graphs.chat as chat_graph_module

    answers = iter(
        [
            AIMessage(content="<think>first try</think>answer one"),
            AIMessage(content="answer two"),
            AIMessage(content="answer three"),
        ]
    )
    prompts: list = []

    class Model:
        async def ainvoke(self, messages):
            prompts.append(messages)
            return next(answers)

    graph = chat_graph_module.agent_state.compile(
        checkpointer=HybridSqliteSaver(
            sqlite3.connect(":memory:", check_same_thread=False)
        )
    )
    thread_id = f"chat_session:turns-{uuid4()}"
    session = MagicMock(model_override=None, save=AsyncMock())
    monkeypatch.setattr(
        chat_graph_module, "provision_langchain_model", AsyncMock(return_value=Model())
    )
    monkeypatch.setattr(chat_router, "chat_graph", graph)
    monkeypatch.setattr(
        chat_router, "get_session_or_404", AsyncMock(return_value=(thread_id, session))
    )
    monkeypatch.setattr(chat_router, "repo_query", AsyncMock(return_value=[]))

    async def prepare(request: Any, *args: Any, **kwargs: Any) -> PreparedTurn:
        return PreparedTurn(
            context=request.context or {},
            prompt={"instructions": "Answer like a librarian.", "memories": []},
            meta={"retrieval": {"mode": "full", "steps": []}, "passages": []},
        )

    monkeypatch.setattr(chat_router, "prepare_chat_turn", prepare)
    return graph, thread_id, prompts


def test_answers_keep_thinking_and_meta_and_regenerate_replaces_the_last_turn(
    real_graph,
):
    from fastapi.testclient import TestClient

    from api.main import app

    graph, thread_id, prompts = real_graph
    client = TestClient(app)

    def ask(message: str, **extra: Any):
        return client.post(
            "/api/chat/execute",
            json={"session_id": thread_id, "message": message, "context": {}, **extra},
        )

    first = ask("question one")
    assert first.status_code == 200
    body = first.json()["messages"]
    assert body[1]["content"] == "answer one"
    assert body[1]["meta"]["thinking"] == "first try"
    assert body[1]["meta"]["retrieval"]["mode"] == "full"
    # The notebook's instructions reached the system prompt.
    assert "Answer like a librarian." in prompts[0][0].content

    # Edit and resend: the last question and its answer are replaced.
    edited = ask("question one, edited", replace_last_turn=True)
    assert edited.status_code == 200
    assert [m["content"] for m in edited.json()["messages"]] == [
        "question one, edited",
        "answer two",
    ]

    # Regenerate (same text): still one question, a new answer.
    again = ask("question one, edited", replace_last_turn=True)
    assert [m["content"] for m in again.json()["messages"]] == [
        "question one, edited",
        "answer three",
    ]


def test_regenerate_without_a_question_is_refused(real_graph):
    from fastapi.testclient import TestClient

    from api.main import app

    _graph, thread_id, _prompts = real_graph
    response = TestClient(app).post(
        "/api/chat/execute",
        json={
            "session_id": thread_id,
            "message": "hello",
            "context": {},
            "replace_last_turn": True,
        },
    )
    assert response.status_code == 400
