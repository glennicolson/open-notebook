"""LangGraph checkpointers for the chat graphs.

`SurrealCheckpointSaver` keeps chat threads in the main SurrealDB database
(tables `chat_checkpoint` and `chat_checkpoint_write`, migration 38). It is
async-only, like every other database path in the app: both chat graphs run on
`ainvoke` / `astream` / `aget_state` / `aupdate_state` (ADR-018).

The saver does the LangGraph bookkeeping (serialization, version numbers,
pending writes, pruning) and delegates storage to a small `CheckpointStore`.
`SurrealCheckpointStore` is the real one; tests swap in
`InMemoryCheckpointStore` so the saver can be exercised without a database.

`HybridSqliteSaver` is the pre-ADR-018 saver. No graph uses it any more; it
stays for reading a legacy `checkpoints.sqlite` during the one-time import
(`open_notebook/utils/checkpoint_migration.py`) and for test graphs.
"""

import asyncio
import base64
import hashlib
import json
import random
from typing import (
    Any,
    AsyncIterator,
    Dict,
    List,
    Optional,
    Protocol,
    Sequence,
    Tuple,
    cast,
)

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    PendingWrite,
    get_checkpoint_id,
    get_checkpoint_metadata,
    writes_sort_key,
)
from langgraph.checkpoint.sqlite import SqliteSaver
from surrealdb import RecordID

from open_notebook.database.batch import repo_query_all
from open_notebook.database.repository import repo_query

CHECKPOINT_TABLE = "chat_checkpoint"
WRITE_TABLE = "chat_checkpoint_write"

# The app only ever reads a thread's latest state, but LangGraph links each
# checkpoint to its parent and attaches pending writes to the newest one. A few
# generations are kept so an in-flight turn never points at a pruned row; older
# ones are dropped, because every checkpoint repeats the whole thread (and the
# context sent with it), so unbounded history grows quadratically.
DEFAULT_KEEP_CHECKPOINTS = 10


def checkpoint_key(thread_id: str, checkpoint_ns: str, checkpoint_id: str) -> str:
    """Stable record key for a checkpoint: the same triple always maps to it."""
    raw = "\x1f".join((thread_id, checkpoint_ns, checkpoint_id))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def write_key(
    thread_id: str, checkpoint_ns: str, checkpoint_id: str, task_id: str, idx: int
) -> str:
    """Stable record key for a pending write."""
    raw = "\x1f".join((thread_id, checkpoint_ns, checkpoint_id, task_id, str(idx)))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def encode_blob(data: Optional[bytes]) -> Optional[str]:
    return None if data is None else base64.b64encode(data).decode("ascii")


def decode_blob(data: Optional[str]) -> bytes:
    return b"" if not data else base64.b64decode(data)


class CheckpointStore(Protocol):
    """Storage the saver needs. Rows are plain dicts of the table's fields."""

    async def upsert_checkpoint(self, row: Dict[str, Any], keep: int) -> None: ...

    async def get_checkpoint(
        self, thread_id: str, checkpoint_ns: str, checkpoint_id: Optional[str]
    ) -> Optional[Dict[str, Any]]: ...

    async def list_checkpoints(
        self,
        thread_id: Optional[str],
        checkpoint_ns: Optional[str],
        checkpoint_id: Optional[str],
        before: Optional[str],
    ) -> List[Dict[str, Any]]: ...

    async def upsert_writes(
        self, rows: List[Dict[str, Any]], overwrite: bool
    ) -> None: ...

    async def get_writes(
        self, thread_id: str, checkpoint_ns: str, checkpoint_id: str
    ) -> List[Dict[str, Any]]: ...

    async def delete_thread(self, thread_id: str) -> None: ...


class SurrealCheckpointStore:
    """`CheckpointStore` over the repo layer (one connection per call)."""

    async def upsert_checkpoint(self, row: Dict[str, Any], keep: int) -> None:
        key = checkpoint_key(
            row["thread_id"], row["checkpoint_ns"], row["checkpoint_id"]
        )
        query = "UPSERT $record CONTENT $data;"
        params: Dict[str, Any] = {
            "record": RecordID(CHECKPOINT_TABLE, key),
            "data": row,
        }
        if keep > 0:
            # Same round trip: find the id of the first generation beyond the
            # keep window and drop it and everything older, with its writes.
            query += """
            LET $cut = (
                SELECT VALUE checkpoint_id FROM chat_checkpoint
                WHERE thread_id = $thread_id AND checkpoint_ns = $checkpoint_ns
                ORDER BY checkpoint_id DESC LIMIT 1 START $keep
            )[0];
            IF $cut != NONE {
                DELETE chat_checkpoint_write
                    WHERE thread_id = $thread_id AND checkpoint_ns = $checkpoint_ns
                    AND checkpoint_id <= $cut;
                DELETE chat_checkpoint
                    WHERE thread_id = $thread_id AND checkpoint_ns = $checkpoint_ns
                    AND checkpoint_id <= $cut;
            };
            """
            params.update(
                thread_id=row["thread_id"],
                checkpoint_ns=row["checkpoint_ns"],
                keep=keep,
            )
        await repo_query_all(query, params)

    async def get_checkpoint(
        self, thread_id: str, checkpoint_ns: str, checkpoint_id: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        if checkpoint_id:
            rows = await repo_query(
                "SELECT * FROM chat_checkpoint WHERE thread_id = $thread_id "
                "AND checkpoint_ns = $checkpoint_ns AND checkpoint_id = $checkpoint_id "
                "LIMIT 1",
                {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": checkpoint_id,
                },
            )
        else:
            rows = await repo_query(
                "SELECT * FROM chat_checkpoint WHERE thread_id = $thread_id "
                "AND checkpoint_ns = $checkpoint_ns "
                "ORDER BY checkpoint_id DESC LIMIT 1",
                {"thread_id": thread_id, "checkpoint_ns": checkpoint_ns},
            )
        return rows[0] if rows else None

    async def list_checkpoints(
        self,
        thread_id: Optional[str],
        checkpoint_ns: Optional[str],
        checkpoint_id: Optional[str],
        before: Optional[str],
    ) -> List[Dict[str, Any]]:
        wheres: List[str] = []
        params: Dict[str, Any] = {}
        if thread_id is not None:
            wheres.append("thread_id = $thread_id")
            params["thread_id"] = thread_id
        if checkpoint_ns is not None:
            wheres.append("checkpoint_ns = $checkpoint_ns")
            params["checkpoint_ns"] = checkpoint_ns
        if checkpoint_id is not None:
            wheres.append("checkpoint_id = $checkpoint_id")
            params["checkpoint_id"] = checkpoint_id
        if before is not None:
            wheres.append("checkpoint_id < $before")
            params["before"] = before
        where = f" WHERE {' AND '.join(wheres)}" if wheres else ""
        return await repo_query(
            f"SELECT * FROM chat_checkpoint{where} ORDER BY checkpoint_id DESC",
            params,
        )

    async def upsert_writes(self, rows: List[Dict[str, Any]], overwrite: bool) -> None:
        if not rows:
            return
        records = [
            {
                **row,
                "id": RecordID(
                    WRITE_TABLE,
                    write_key(
                        row["thread_id"],
                        row["checkpoint_ns"],
                        row["checkpoint_id"],
                        row["task_id"],
                        row["idx"],
                    ),
                ),
            }
            for row in rows
        ]
        if overwrite:
            query = (
                "INSERT INTO chat_checkpoint_write $rows ON DUPLICATE KEY UPDATE "
                "channel = $input.channel, type = $input.type, "
                "value = $input.value, task_path = $input.task_path;"
            )
        else:
            query = "INSERT IGNORE INTO chat_checkpoint_write $rows;"
        await repo_query_all(query, {"rows": records})

    async def get_writes(
        self, thread_id: str, checkpoint_ns: str, checkpoint_id: str
    ) -> List[Dict[str, Any]]:
        return await repo_query(
            "SELECT * FROM chat_checkpoint_write WHERE thread_id = $thread_id "
            "AND checkpoint_ns = $checkpoint_ns AND checkpoint_id = $checkpoint_id",
            {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            },
        )

    async def delete_thread(self, thread_id: str) -> None:
        await repo_query_all(
            "DELETE chat_checkpoint_write WHERE thread_id = $thread_id; "
            "DELETE chat_checkpoint WHERE thread_id = $thread_id;",
            {"thread_id": thread_id},
        )


class InMemoryCheckpointStore:
    """Dict-backed `CheckpointStore` for tests; same contract as the real one."""

    def __init__(self) -> None:
        self.checkpoints: Dict[str, Dict[str, Any]] = {}
        self.writes: Dict[str, Dict[str, Any]] = {}

    async def upsert_checkpoint(self, row: Dict[str, Any], keep: int) -> None:
        key = checkpoint_key(
            row["thread_id"], row["checkpoint_ns"], row["checkpoint_id"]
        )
        self.checkpoints[key] = dict(row)
        if keep <= 0:
            return
        generations = sorted(
            (
                r["checkpoint_id"]
                for r in self.checkpoints.values()
                if r["thread_id"] == row["thread_id"]
                and r["checkpoint_ns"] == row["checkpoint_ns"]
            ),
            reverse=True,
        )
        if len(generations) <= keep:
            return
        cut = generations[keep]

        def stale(r: Dict[str, Any]) -> bool:
            return (
                r["thread_id"] == row["thread_id"]
                and r["checkpoint_ns"] == row["checkpoint_ns"]
                and r["checkpoint_id"] <= cut
            )

        self.checkpoints = {k: r for k, r in self.checkpoints.items() if not stale(r)}
        self.writes = {k: r for k, r in self.writes.items() if not stale(r)}

    async def get_checkpoint(
        self, thread_id: str, checkpoint_ns: str, checkpoint_id: Optional[str]
    ) -> Optional[Dict[str, Any]]:
        rows = await self.list_checkpoints(
            thread_id, checkpoint_ns, checkpoint_id, None
        )
        return rows[0] if rows else None

    async def list_checkpoints(
        self,
        thread_id: Optional[str],
        checkpoint_ns: Optional[str],
        checkpoint_id: Optional[str],
        before: Optional[str],
    ) -> List[Dict[str, Any]]:
        rows = [
            dict(r)
            for r in self.checkpoints.values()
            if (thread_id is None or r["thread_id"] == thread_id)
            and (checkpoint_ns is None or r["checkpoint_ns"] == checkpoint_ns)
            and (checkpoint_id is None or r["checkpoint_id"] == checkpoint_id)
            and (before is None or r["checkpoint_id"] < before)
        ]
        return sorted(rows, key=lambda r: r["checkpoint_id"], reverse=True)

    async def upsert_writes(self, rows: List[Dict[str, Any]], overwrite: bool) -> None:
        for row in rows:
            key = write_key(
                row["thread_id"],
                row["checkpoint_ns"],
                row["checkpoint_id"],
                row["task_id"],
                row["idx"],
            )
            if overwrite or key not in self.writes:
                self.writes[key] = dict(row)

    async def get_writes(
        self, thread_id: str, checkpoint_ns: str, checkpoint_id: str
    ) -> List[Dict[str, Any]]:
        return [
            dict(r)
            for r in self.writes.values()
            if r["thread_id"] == thread_id
            and r["checkpoint_ns"] == checkpoint_ns
            and r["checkpoint_id"] == checkpoint_id
        ]

    async def delete_thread(self, thread_id: str) -> None:
        self.checkpoints = {
            k: r for k, r in self.checkpoints.items() if r["thread_id"] != thread_id
        }
        self.writes = {
            k: r for k, r in self.writes.items() if r["thread_id"] != thread_id
        }


_ASYNC_ONLY = (
    "SurrealCheckpointSaver is async-only: use ainvoke / astream / aget_state / "
    "aupdate_state on the graph instead of their synchronous counterparts."
)


class SurrealCheckpointSaver(BaseCheckpointSaver[str]):
    """Async LangGraph checkpointer backed by SurrealDB."""

    def __init__(
        self,
        store: Optional[CheckpointStore] = None,
        *,
        keep_checkpoints: int = DEFAULT_KEEP_CHECKPOINTS,
    ) -> None:
        super().__init__()
        self.store: CheckpointStore = store or SurrealCheckpointStore()
        self.keep_checkpoints = keep_checkpoints

    # --- reads ---------------------------------------------------------------

    async def _to_tuple(self, row: Dict[str, Any]) -> CheckpointTuple:
        thread_id = row["thread_id"]
        checkpoint_ns = row.get("checkpoint_ns") or ""
        checkpoint_id = row["checkpoint_id"]
        parent_id = row.get("parent_checkpoint_id")
        writes = await self.store.get_writes(thread_id, checkpoint_ns, checkpoint_id)
        ordered = sorted(
            writes,
            key=lambda w: writes_sort_key(
                w.get("task_path") or "", w["task_id"], w["idx"]
            ),
        )
        pending: List[PendingWrite] = [
            (
                w["task_id"],
                w["channel"],
                self.serde.loads_typed((w.get("type") or "", decode_blob(w["value"]))),
            )
            for w in ordered
        ]
        metadata_raw = row.get("metadata")
        return CheckpointTuple(
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": checkpoint_id,
                }
            },
            checkpoint=self.serde.loads_typed(
                (row["type"], decode_blob(row["checkpoint"]))
            ),
            metadata=cast(
                CheckpointMetadata, json.loads(metadata_raw) if metadata_raw else {}
            ),
            parent_config=(
                {
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": checkpoint_ns,
                        "checkpoint_id": parent_id,
                    }
                }
                if parent_id
                else None
            ),
            pending_writes=pending,
        )

    async def aget_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        configurable = config["configurable"]
        row = await self.store.get_checkpoint(
            str(configurable["thread_id"]),
            configurable.get("checkpoint_ns", ""),
            get_checkpoint_id(config),
        )
        return await self._to_tuple(row) if row else None

    async def alist(
        self,
        config: Optional[RunnableConfig],
        *,
        filter: Optional[Dict[str, Any]] = None,
        before: Optional[RunnableConfig] = None,
        limit: Optional[int] = None,
    ) -> AsyncIterator[CheckpointTuple]:
        thread_id: Optional[str] = None
        checkpoint_ns: Optional[str] = None
        checkpoint_id: Optional[str] = None
        if config is not None:
            thread_id = str(config["configurable"]["thread_id"])
            checkpoint_ns = config["configurable"].get("checkpoint_ns")
            checkpoint_id = get_checkpoint_id(config)
        rows = await self.store.list_checkpoints(
            thread_id,
            checkpoint_ns,
            checkpoint_id,
            get_checkpoint_id(before) if before is not None else None,
        )
        yielded = 0
        for row in rows:
            if limit is not None and yielded >= limit:
                return
            if filter:
                metadata = json.loads(row.get("metadata") or "{}")
                if any(metadata.get(k) != v for k, v in filter.items()):
                    continue
            yielded += 1
            yield await self._to_tuple(row)

    # --- writes --------------------------------------------------------------

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        thread_id = str(config["configurable"]["thread_id"])
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        type_, blob = self.serde.dumps_typed(checkpoint)
        await self.store.upsert_checkpoint(
            {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint["id"],
                "parent_checkpoint_id": config["configurable"].get("checkpoint_id"),
                "type": type_,
                "checkpoint": encode_blob(blob),
                "metadata": json.dumps(
                    get_checkpoint_metadata(config, metadata), ensure_ascii=False
                ),
            },
            self.keep_checkpoints,
        )
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[Tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        configurable = config["configurable"]
        rows: List[Dict[str, Any]] = []
        for idx, (channel, value) in enumerate(writes):
            type_, blob = self.serde.dumps_typed(value)
            rows.append(
                {
                    "thread_id": str(configurable["thread_id"]),
                    "checkpoint_ns": str(configurable.get("checkpoint_ns", "")),
                    "checkpoint_id": str(configurable["checkpoint_id"]),
                    "task_id": task_id,
                    "task_path": task_path,
                    "idx": WRITES_IDX_MAP.get(channel, idx),
                    "channel": channel,
                    "type": type_,
                    "value": encode_blob(blob),
                }
            )
        # Special channels (errors, interrupts) overwrite; regular writes keep
        # the first value, as LangGraph's own savers do.
        overwrite = all(w[0] in WRITES_IDX_MAP for w in writes)
        await self.store.upsert_writes(rows, overwrite)

    async def adelete_thread(self, thread_id: str) -> None:
        await self.store.delete_thread(str(thread_id))

    def get_next_version(self, current: Optional[str], channel: None) -> str:
        """Same scheme as `SqliteSaver`, so imported threads keep advancing."""
        if current is None:
            current_v = 0
        elif isinstance(current, int):
            current_v = current
        else:
            current_v = int(current.split(".")[0])
        return f"{current_v + 1:032}.{random.random():016}"

    # --- sync API: not supported ---------------------------------------------

    def get_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        raise NotImplementedError(_ASYNC_ONLY)

    def list(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError(_ASYNC_ONLY)

    def put(self, *args: Any, **kwargs: Any) -> RunnableConfig:
        raise NotImplementedError(_ASYNC_ONLY)

    def put_writes(self, *args: Any, **kwargs: Any) -> None:
        raise NotImplementedError(_ASYNC_ONLY)

    def delete_thread(self, thread_id: str) -> None:
        raise NotImplementedError(_ASYNC_ONLY)


# One saver for both chat graphs; it holds no connection, so sharing is free.
chat_checkpointer = SurrealCheckpointSaver()


async def delete_chat_thread(thread_id: str) -> None:
    """Drop a chat session's history; called when the session is deleted."""
    await chat_checkpointer.adelete_thread(thread_id)


class HybridSqliteSaver(SqliteSaver):
    """Legacy: `SqliteSaver` with async delegates on a worker thread.

    Not used by the chat graphs since ADR-018. Kept for the one-time import of
    a legacy checkpoint file and for test graphs that want a local store.
    """

    async def aget_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        return await asyncio.to_thread(self.get_tuple, config)

    async def aget(self, config: RunnableConfig) -> Optional[Checkpoint]:
        return await asyncio.to_thread(self.get, config)  # type: ignore[attr-defined]

    async def alist(
        self,
        config: Optional[RunnableConfig],
        *,
        filter: Optional[dict[str, Any]] = None,
        before: Optional[RunnableConfig] = None,
        limit: Optional[int] = None,
    ) -> AsyncIterator[CheckpointTuple]:
        items = await asyncio.to_thread(
            lambda: list(self.list(config, filter=filter, before=before, limit=limit))
        )
        for item in items:
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await asyncio.to_thread(
            self.put, config, checkpoint, metadata, new_versions
        )

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[Tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        return await asyncio.to_thread(
            self.put_writes, config, writes, task_id, task_path
        )

    async def adelete_thread(self, thread_id: str) -> None:
        return await asyncio.to_thread(self.delete_thread, thread_id)


__all__ = [
    "BaseCheckpointSaver",
    "CheckpointStore",
    "HybridSqliteSaver",
    "InMemoryCheckpointStore",
    "SurrealCheckpointSaver",
    "SurrealCheckpointStore",
    "chat_checkpointer",
    "delete_chat_thread",
]
