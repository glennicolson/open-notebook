"""One-time import of chat history from the legacy SQLite checkpoint file.

The fixture is a real checkpoint database: a LangGraph graph run on
`SqliteSaver` writes it, exactly as the pre-ADR-018 chat graphs did.
"""

import os
import shutil
import sqlite3
from typing import Annotated, Optional

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

from open_notebook.utils.checkpoint_migration import (
    import_legacy_chat_history,
    migrate_sqlite_checkpoints,
)
from open_notebook.utils.checkpointing import (
    InMemoryCheckpointStore,
    SurrealCheckpointSaver,
)


class _State(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    context: Optional[dict]
    model_override: Optional[str]


def _builder(asynchronous: bool):
    def answer(state):
        asked = sum(1 for m in state["messages"] if m.type == "human")
        return {"messages": [AIMessage(content=f"answer {asked}")]}

    async def answer_async(state):
        return answer(state)

    builder = StateGraph(_State)
    builder.add_node("agent", answer_async if asynchronous else answer)
    builder.add_edge(START, "agent")
    builder.add_edge("agent", END)
    return builder


def _config(thread_id: str) -> RunnableConfig:
    return RunnableConfig(configurable={"thread_id": thread_id})


THREADS = {
    "chat_session:notebookchat": ["first question", "second question", "third"],
    "chat_session:sourcechat": ["only question"],
}


@pytest.fixture
def legacy_file(tmp_path) -> str:
    """A `checkpoints.sqlite` as the old chat graphs left it."""
    path = str(tmp_path / "sqlite-db" / "checkpoints.sqlite")
    os.makedirs(os.path.dirname(path))
    conn = sqlite3.connect(path, check_same_thread=False)
    graph = _builder(asynchronous=False).compile(checkpointer=SqliteSaver(conn))
    for thread_id, questions in THREADS.items():
        for question in questions:
            graph.invoke(
                {
                    "messages": [HumanMessage(content=question)],
                    "context": {"sources": [{"id": "source:1", "text": "ctx"}]},
                },
                _config(thread_id),
            )
    conn.close()
    return path


async def _history(store, thread_id: str):
    graph = _builder(asynchronous=True).compile(
        checkpointer=SurrealCheckpointSaver(store)
    )
    state = await graph.aget_state(_config(thread_id))
    return [(m.type, m.content) for m in state.values.get("messages", [])]


@pytest.mark.asyncio
async def test_threads_are_imported_and_the_file_is_kept_as_migrated(legacy_file):
    store = InMemoryCheckpointStore()

    result = await migrate_sqlite_checkpoints(legacy_file, store)

    assert result.status == "imported"
    assert (result.threads_found, result.threads_imported) == (2, 2)
    assert await _history(store, "chat_session:notebookchat") == [
        ("human", "first question"),
        ("ai", "answer 1"),
        ("human", "second question"),
        ("ai", "answer 2"),
        ("human", "third"),
        ("ai", "answer 3"),
    ]
    assert await _history(store, "chat_session:sourcechat") == [
        ("human", "only question"),
        ("ai", "answer 1"),
    ]
    # Renamed, never deleted, and still a readable database with every row.
    assert not os.path.exists(legacy_file)
    assert result.renamed_to == legacy_file + ".migrated"
    conn = sqlite3.connect(result.renamed_to)
    assert conn.execute("SELECT count(*) FROM checkpoints").fetchone()[0] > 2
    conn.close()


@pytest.mark.asyncio
async def test_an_imported_thread_continues_on_the_new_saver(legacy_file):
    store = InMemoryCheckpointStore()
    await migrate_sqlite_checkpoints(legacy_file, store)
    graph = _builder(asynchronous=True).compile(
        checkpointer=SurrealCheckpointSaver(store)
    )

    await graph.ainvoke(
        {"messages": [HumanMessage(content="after the move")]},
        _config("chat_session:sourcechat"),
    )

    assert await _history(store, "chat_session:sourcechat") == [
        ("human", "only question"),
        ("ai", "answer 1"),
        ("human", "after the move"),
        ("ai", "answer 2"),
    ]


@pytest.mark.asyncio
async def test_a_second_run_is_a_no_op(legacy_file):
    store = InMemoryCheckpointStore()
    copy = legacy_file + ".copy"
    shutil.copy(legacy_file, copy)

    await migrate_sqlite_checkpoints(legacy_file, store)
    snapshot = dict(store.checkpoints)
    again = await migrate_sqlite_checkpoints(legacy_file, store)
    replay = await migrate_sqlite_checkpoints(copy, store)

    assert again.status == "no_file"
    # The same data offered again (a restored file, a crash before the rename).
    assert (replay.threads_imported, replay.threads_skipped) == (0, 2)
    assert store.checkpoints == snapshot


@pytest.mark.asyncio
async def test_a_thread_that_moved_on_is_not_overwritten(legacy_file):
    store = InMemoryCheckpointStore()
    copy = legacy_file + ".copy"
    shutil.copy(legacy_file, copy)
    await migrate_sqlite_checkpoints(legacy_file, store)
    graph = _builder(asynchronous=True).compile(
        checkpointer=SurrealCheckpointSaver(store)
    )
    await graph.ainvoke(
        {"messages": [HumanMessage(content="newer")]},
        _config("chat_session:sourcechat"),
    )

    await migrate_sqlite_checkpoints(copy, store)

    assert (await _history(store, "chat_session:sourcechat"))[-2:] == [
        ("human", "newer"),
        ("ai", "answer 2"),
    ]


@pytest.mark.asyncio
async def test_a_failed_thread_leaves_the_file_for_the_next_start(legacy_file):
    class FlakyStore(InMemoryCheckpointStore):
        async def upsert_checkpoint(self, row, keep):
            if row["thread_id"] == "chat_session:sourcechat":
                raise RuntimeError("database went away")
            await super().upsert_checkpoint(row, keep)

    store = FlakyStore()

    result = await migrate_sqlite_checkpoints(legacy_file, store)

    assert result.status == "partial"
    assert (result.threads_imported, result.threads_failed) == (1, 1)
    assert os.path.exists(legacy_file) and result.renamed_to is None

    # Next start, database back: the rest is imported, nothing is duplicated.
    healthy = InMemoryCheckpointStore()
    healthy.checkpoints, healthy.writes = store.checkpoints, store.writes
    retry = await migrate_sqlite_checkpoints(legacy_file, healthy)
    assert (retry.status, retry.threads_imported, retry.threads_skipped) == (
        "imported",
        1,
        1,
    )
    assert not os.path.exists(legacy_file)


@pytest.mark.asyncio
async def test_missing_empty_and_foreign_files(tmp_path):
    store = InMemoryCheckpointStore()

    missing = await migrate_sqlite_checkpoints(str(tmp_path / "nope.sqlite"), store)
    assert missing.status == "no_file"

    # What the old code left behind on an install that never chatted.
    empty = tmp_path / "checkpoints.sqlite"
    sqlite3.connect(empty).close()
    result = await migrate_sqlite_checkpoints(str(empty), store)
    assert result.status == "empty" and not empty.exists()
    assert os.path.exists(str(empty) + ".migrated")

    # Not a database at all: reported, and left exactly where it is.
    foreign = tmp_path / "other.sqlite"
    foreign.write_bytes(b"this is not a sqlite database, just some bytes " * 40)
    result = await migrate_sqlite_checkpoints(str(foreign), store)
    assert result.status == "unreadable" and foreign.exists()
    assert store.checkpoints == {}


@pytest.mark.asyncio
async def test_an_existing_migrated_file_is_not_overwritten(legacy_file):
    earlier = legacy_file + ".migrated"
    with open(earlier, "w") as f:
        f.write("earlier run")

    result = await migrate_sqlite_checkpoints(legacy_file, InMemoryCheckpointStore())

    assert result.renamed_to and result.renamed_to != earlier
    assert result.renamed_to.startswith(earlier + ".")
    with open(earlier) as f:
        assert f.read() == "earlier run"


@pytest.mark.asyncio
async def test_the_startup_hook_never_raises(monkeypatch):
    import open_notebook.utils.checkpoint_migration as module

    async def boom(*args, **kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(module, "migrate_sqlite_checkpoints", boom)

    assert await import_legacy_chat_history() is None
