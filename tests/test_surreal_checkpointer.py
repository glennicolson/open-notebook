"""SurrealCheckpointSaver: the async LangGraph checkpointer behind chat (ADR-021).

The saver's bookkeeping is exercised through real LangGraph graphs over
`InMemoryCheckpointStore`; `SurrealCheckpointStore` is checked for the queries
it sends. One test runs against a live SurrealDB when
`OPEN_NOTEBOOK_TEST_SURREAL_URL` is set.
"""

import asyncio
import json
import os
from typing import Annotated, AsyncIterator, Optional, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import Request
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    RemoveMessage,
)
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

from open_notebook.utils import checkpointing
from open_notebook.utils.checkpointing import (
    InMemoryCheckpointStore,
    SurrealCheckpointSaver,
    SurrealCheckpointStore,
)


class _State(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    context: dict
    notebook: object
    model_override: Optional[str]


def _echo_graph(saver: SurrealCheckpointSaver):
    """One async node answering `answer <n>` for the n-th human message."""

    async def node(state):
        asked = sum(1 for m in state["messages"] if m.type == "human")
        return {"messages": [AIMessage(content=f"answer {asked}")]}

    builder = StateGraph(_State)
    builder.add_node("agent", node)
    builder.add_edge(START, "agent")
    builder.add_edge("agent", END)
    return builder.compile(checkpointer=saver)


def _config(thread_id: str) -> RunnableConfig:
    return RunnableConfig(configurable={"thread_id": thread_id})


async def _history(graph, thread_id: str):
    state = await graph.aget_state(_config(thread_id))
    return [(m.type, m.content) for m in state.values.get("messages", [])]


@pytest.mark.asyncio
async def test_turns_accumulate_and_threads_are_isolated():
    graph = _echo_graph(SurrealCheckpointSaver(InMemoryCheckpointStore()))

    await graph.ainvoke({"messages": [HumanMessage(content="one")]}, _config("a"))
    await graph.ainvoke({"messages": [HumanMessage(content="two")]}, _config("a"))
    await graph.ainvoke({"messages": [HumanMessage(content="solo")]}, _config("b"))

    assert await _history(graph, "a") == [
        ("human", "one"),
        ("ai", "answer 1"),
        ("human", "two"),
        ("ai", "answer 2"),
    ]
    assert await _history(graph, "b") == [("human", "solo"), ("ai", "answer 1")]
    assert await _history(graph, "never-used") == []


@pytest.mark.asyncio
async def test_update_state_can_remove_a_message():
    graph = _echo_graph(SurrealCheckpointSaver(InMemoryCheckpointStore()))
    await graph.ainvoke(
        {"messages": [HumanMessage(content="q", id="h1")]}, _config("t")
    )

    await graph.aupdate_state(_config("t"), {"messages": [RemoveMessage(id="h1")]})

    assert await _history(graph, "t") == [("ai", "answer 1")]


@pytest.mark.asyncio
async def test_old_generations_are_pruned_with_their_writes():
    store = InMemoryCheckpointStore()
    graph = _echo_graph(SurrealCheckpointSaver(store, keep_checkpoints=3))

    for i in range(6):
        await graph.ainvoke({"messages": [HumanMessage(content=f"q{i}")]}, _config("t"))

    kept = {r["checkpoint_id"] for r in store.checkpoints.values()}
    assert len(kept) == 3
    assert all(w["checkpoint_id"] in kept for w in store.writes.values())
    # Pruning never costs history: the latest checkpoint carries all of it.
    assert len(await _history(graph, "t")) == 12


@pytest.mark.asyncio
async def test_delete_thread_removes_only_that_thread():
    saver = SurrealCheckpointSaver(InMemoryCheckpointStore())
    graph = _echo_graph(saver)
    await graph.ainvoke({"messages": [HumanMessage(content="x")]}, _config("gone"))
    await graph.ainvoke({"messages": [HumanMessage(content="y")]}, _config("kept"))

    await saver.adelete_thread("gone")

    assert await _history(graph, "gone") == []
    assert await _history(graph, "kept") == [("human", "y"), ("ai", "answer 1")]


@pytest.mark.asyncio
async def test_alist_orders_newest_first_and_honours_limit_before_and_filter():
    saver = SurrealCheckpointSaver(InMemoryCheckpointStore(), keep_checkpoints=0)
    graph = _echo_graph(saver)
    await graph.ainvoke({"messages": [HumanMessage(content="x")]}, _config("t"))

    everything = [c async for c in saver.alist(_config("t"))]
    ids = [c.config["configurable"]["checkpoint_id"] for c in everything]
    assert ids == sorted(ids, reverse=True)
    assert len(ids) >= 3

    assert len([c async for c in saver.alist(_config("t"), limit=2)]) == 2
    older = [c async for c in saver.alist(_config("t"), before=everything[0].config)]
    assert [c.config["configurable"]["checkpoint_id"] for c in older] == ids[1:]
    from_input = [
        c async for c in saver.alist(_config("t"), filter={"source": "input"})
    ]
    assert from_input and all(c.metadata["source"] == "input" for c in from_input)


@pytest.mark.asyncio
async def test_regular_writes_keep_the_first_value_special_ones_overwrite():
    store = InMemoryCheckpointStore()
    saver = SurrealCheckpointSaver(store)
    config = RunnableConfig(
        configurable={"thread_id": "t", "checkpoint_ns": "", "checkpoint_id": "c1"}
    )

    await saver.aput_writes(config, [("messages", "first")], task_id="task")
    await saver.aput_writes(config, [("messages", "second")], task_id="task")
    await saver.aput_writes(config, [("__error__", "boom")], task_id="task")
    await saver.aput_writes(config, [("__error__", "bang")], task_id="task")

    values = {
        w["channel"]: saver.serde.loads_typed(
            (w["type"], checkpointing.decode_blob(w["value"]))
        )
        for w in store.writes.values()
    }
    assert values == {"messages": "first", "__error__": "bang"}


def test_versions_continue_from_sqlite_style_and_integer_versions():
    saver = SurrealCheckpointSaver(InMemoryCheckpointStore())

    first = saver.get_next_version(None, None)
    after_sqlite = saver.get_next_version(f"{7:032}.0.123", None)
    after_int = saver.get_next_version(cast(str, 41), None)

    assert int(first.split(".")[0]) == 1
    assert int(after_sqlite.split(".")[0]) == 8
    assert int(after_int.split(".")[0]) == 42
    assert first < after_sqlite < after_int  # lexicographic, as LangGraph compares


def test_the_sync_api_is_refused_with_a_pointer_to_the_async_one():
    saver = SurrealCheckpointSaver(InMemoryCheckpointStore())
    graph = _echo_graph(saver)

    with pytest.raises(NotImplementedError, match="async-only"):
        graph.get_state(_config("t"))
    with pytest.raises(NotImplementedError, match="async-only"):
        saver.put(_config("t"), {}, {}, {})  # type: ignore[arg-type]


def test_both_chat_graphs_run_on_the_surreal_saver():
    from open_notebook.graphs.chat import graph as chat_graph
    from open_notebook.graphs.source_chat import (
        call_model_with_source_context,
        source_chat_graph,
    )

    assert isinstance(chat_graph.checkpointer, SurrealCheckpointSaver)
    assert isinstance(source_chat_graph.checkpointer, SurrealCheckpointSaver)
    # The new-event-loop workaround is gone: the node is a plain coroutine.
    assert asyncio.iscoroutinefunction(call_model_with_source_context)


# --- SurrealCheckpointStore: what reaches the database ------------------------


@pytest.mark.asyncio
async def test_store_binds_values_and_keys_rows_by_their_natural_key(monkeypatch):
    run_all = AsyncMock(return_value=[])
    monkeypatch.setattr(checkpointing, "repo_query_all", run_all)
    store = SurrealCheckpointStore()
    row = {
        "thread_id": "chat_session:x'; DELETE notebook; --",
        "checkpoint_ns": "",
        "checkpoint_id": "c1",
        "parent_checkpoint_id": None,
        "type": "msgpack",
        "checkpoint": "AAAA",
        "metadata": "{}",
    }

    await store.upsert_checkpoint(dict(row), keep=5)
    await store.upsert_checkpoint(dict(row), keep=5)

    (query, params), _ = run_all.call_args
    assert "DELETE notebook" not in query  # the thread id is bound, not inlined
    assert params["thread_id"] == row["thread_id"] and params["keep"] == 5
    first, second = (call.args[1]["record"] for call in run_all.call_args_list)
    assert str(first) == str(second)  # same key twice: an upsert, not a new row


@pytest.mark.asyncio
async def test_store_reads_the_latest_checkpoint_when_no_id_is_given(monkeypatch):
    query = AsyncMock(return_value=[{"checkpoint_id": "c9"}])
    monkeypatch.setattr(checkpointing, "repo_query", query)

    row = await SurrealCheckpointStore().get_checkpoint("t", "", None)

    assert row == {"checkpoint_id": "c9"}
    sql, params = query.call_args.args
    assert "ORDER BY checkpoint_id DESC LIMIT 1" in sql
    assert params == {"thread_id": "t", "checkpoint_ns": ""}


@pytest.mark.asyncio
async def test_deleting_a_chat_session_deletes_its_thread(monkeypatch):
    from open_notebook.domain import base as domain_base
    from open_notebook.domain.notebook import ChatSession

    monkeypatch.setattr(domain_base, "repo_delete", AsyncMock(return_value=True))
    dropped = AsyncMock()
    monkeypatch.setattr(checkpointing, "delete_chat_thread", dropped)

    await ChatSession(id="chat_session:abc", title="t").delete()

    dropped.assert_awaited_once_with("chat_session:abc")


@pytest.mark.asyncio
async def test_history_cleanup_failure_does_not_fail_the_session_delete(monkeypatch):
    from open_notebook.domain import base as domain_base
    from open_notebook.domain.notebook import ChatSession

    monkeypatch.setattr(domain_base, "repo_delete", AsyncMock(return_value=True))
    monkeypatch.setattr(
        checkpointing, "delete_chat_thread", AsyncMock(side_effect=RuntimeError("db"))
    )

    assert await ChatSession(id="chat_session:abc", title="t").delete() is True


# --- streaming chat on the new saver (ADR-015 behaviour is unchanged) ----------


class _StreamingFakeModel(BaseChatModel):
    chunks: list[str]
    delay: float = 0.0

    @property
    def _llm_type(self) -> str:
        return "streaming-fake"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        return ChatResult(
            generations=[
                ChatGeneration(message=AIMessage(content="".join(self.chunks)))
            ]
        )

    async def _astream(
        self,
        messages,
        stop=None,
        run_manager: Optional[AsyncCallbackManagerForLLMRun] = None,
        **kwargs,
    ) -> AsyncIterator[ChatGenerationChunk]:
        for piece in self.chunks:
            if self.delay:
                await asyncio.sleep(self.delay)
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=piece))
            if run_manager:
                await run_manager.on_llm_new_token(piece, chunk=chunk)
            yield chunk


def _streaming_graph(chunks: list[str], delay: float = 0.0):
    model = _StreamingFakeModel(chunks=chunks, delay=delay, streaming=True)

    async def node(state, config):
        ai = await model.ainvoke([HumanMessage(content="x")])
        return {"messages": [AIMessage(content=str(ai.content))]}

    builder = StateGraph(_State)
    builder.add_node("agent", node)
    builder.add_edge(START, "agent")
    builder.add_edge("agent", END)
    return builder.compile(
        checkpointer=SurrealCheckpointSaver(InMemoryCheckpointStore())
    )


class _FakeHttpRequest:
    def __init__(self, disconnect_after: Optional[int] = None):
        self.calls = 0
        self.disconnect_after = disconnect_after

    async def is_disconnected(self) -> bool:
        self.calls += 1
        return self.disconnect_after is not None and self.calls > self.disconnect_after


async def _drain(gen) -> list[dict]:
    events = []
    async for frame in gen:
        if frame.startswith("data: "):
            events.append(json.loads(frame[len("data: ") :]))
    return events


@pytest.mark.asyncio
async def test_streamed_turn_is_checkpointed_in_the_surreal_saver(monkeypatch):
    import api.routers.chat as chat_router
    from api.routers.chat import ExecuteChatRequest, _stream_execute_chat

    graph = _streaming_graph(["Hel", "lo ", "there"])
    monkeypatch.setattr(chat_router, "chat_graph", graph)
    session = MagicMock(save=AsyncMock())

    events = await _drain(
        _stream_execute_chat(
            ExecuteChatRequest(session_id="chat_session:s", message="hi", context={}),
            cast(Request, _FakeHttpRequest()),
            "chat_session:s",
            session,
            None,
            None,
        )
    )

    assert [e["type"] for e in events][0] == "user_message"
    assert "".join(e["content"] for e in events if e["type"] == "token") == (
        "Hello there"
    )
    assert events[-1] == {"type": "complete", "content": "Hello there"}
    assert await _history(graph, "chat_session:s") == [
        ("human", "hi"),
        ("ai", "Hello there"),
    ]


@pytest.mark.asyncio
async def test_stop_keeps_the_partial_answer_in_the_surreal_saver(monkeypatch):
    import api.routers.chat as chat_router
    from api.routers.chat import ExecuteChatRequest, _stream_execute_chat

    # The first chunk is long enough to pass the thinking filter's lead buffer,
    # so it reaches the client (and `parts`) before the rest is generated.
    graph = _streaming_graph(["Part " * 100, "ial", " never", " finished"], delay=0.05)
    monkeypatch.setattr(chat_router, "chat_graph", graph)
    session = MagicMock(save=AsyncMock())

    # Let one token through, then report the client gone.
    events = await _drain(
        _stream_execute_chat(
            ExecuteChatRequest(session_id="chat_session:p", message="hi", context={}),
            cast(Request, _FakeHttpRequest(disconnect_after=1)),
            "chat_session:p",
            session,
            None,
            None,
        )
    )

    assert not any(e["type"] == "complete" for e in events)
    history = await _history(graph, "chat_session:p")
    assert history[0] == ("human", "hi")
    assert len(history) == 2 and history[1][0] == "ai"
    assert history[1][1].startswith("Part")
    assert "finished" not in history[1][1]


@pytest.mark.asyncio
async def test_stop_after_the_run_finished_does_not_duplicate_the_answer():
    """A stop noticed after the node checkpointed must not add the text again."""
    from open_notebook.utils.graph_utils import StreamEnd, settle_turn_end

    graph = _echo_graph(SurrealCheckpointSaver(InMemoryCheckpointStore()))
    question = HumanMessage(content="hi", id="q1")
    await graph.ainvoke({"messages": [question]}, _config("t"))

    kept = await settle_turn_end(
        graph, "t", "answer 1", question, as_node="agent", end=StreamEnd.STOP
    )

    assert kept is True
    assert await _history(graph, "t") == [("human", "hi"), ("ai", "answer 1")]


# --- live database (opt-in) ----------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.environ.get("OPEN_NOTEBOOK_TEST_SURREAL_URL"),
    reason="set OPEN_NOTEBOOK_TEST_SURREAL_URL to run against a live SurrealDB",
)
async def test_round_trip_against_a_live_database(monkeypatch):
    """Needs a throwaway SurrealDB with the migrations applied."""
    monkeypatch.setenv("SURREAL_URL", os.environ["OPEN_NOTEBOOK_TEST_SURREAL_URL"])
    saver = SurrealCheckpointSaver(keep_checkpoints=3)
    graph = _echo_graph(saver)
    thread = f"chat_session:live-{os.getpid()}"
    await saver.adelete_thread(thread)
    try:
        for i in range(4):
            await graph.ainvoke(
                {"messages": [HumanMessage(content=f"q{i}")]}, _config(thread)
            )
        assert len(await _history(graph, thread)) == 8
        assert len([c async for c in saver.alist(_config(thread))]) == 3
    finally:
        await saver.adelete_thread(thread)
    assert await _history(graph, thread) == []
