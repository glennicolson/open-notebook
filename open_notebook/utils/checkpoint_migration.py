"""One-time import of chat history from the legacy SQLite checkpoint file.

Before ADR-021 the chat graphs kept their LangGraph checkpoints in
`data/sqlite-db/checkpoints.sqlite`. On startup the API calls
`import_legacy_chat_history()`, which copies every thread's latest checkpoint
(and its pending writes) into SurrealDB and then renames the file to
`checkpoints.sqlite.migrated`.

Properties:

- **Idempotent.** Rows are written under keys derived from
  (thread, namespace, checkpoint id), and a thread that already has that
  checkpoint or a newer one is skipped. A second run, or a run after a crash
  halfway, changes nothing it should not.
- **Never destructive.** The SQLite file is only renamed, and only after every
  thread was imported; a failure leaves it in place for the next startup.
- **Byte-exact.** The serialized blobs are copied as they are (both stores use
  LangGraph's default serializer), so nothing is decoded and re-encoded.

Only the latest checkpoint of each thread is imported: it carries the complete
message history, and the app never reads older generations. The renamed file
still holds all of them.
"""

import asyncio
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from open_notebook.config import LANGGRAPH_CHECKPOINT_FILE
from open_notebook.utils.checkpointing import (
    CheckpointStore,
    SurrealCheckpointStore,
    encode_blob,
)

MIGRATED_SUFFIX = ".migrated"


@dataclass
class CheckpointImportResult:
    status: str  # "no_file" | "empty" | "imported" | "partial" | "unreadable"
    threads_found: int = 0
    threads_imported: int = 0
    threads_skipped: int = 0
    threads_failed: int = 0
    writes_imported: int = 0
    renamed_to: Optional[str] = None
    errors: List[str] = field(default_factory=list)


def _as_text(value: Any) -> str:
    if value is None:
        return "{}"
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode("utf-8", "replace")
    return str(value)


def _as_bytes(value: Any) -> Optional[bytes]:
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    return str(value).encode("utf-8")


def read_legacy_threads(
    path: str,
) -> List[Tuple[Dict[str, Any], List[Dict[str, Any]]]]:
    """Read each thread's latest checkpoint and its writes from the SQLite file.

    Blocking; call it through `asyncio.to_thread`. Opens the file read-only so
    a concurrent old process cannot be disturbed and nothing is created.
    """
    uri = f"file:{os.path.abspath(path)}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "checkpoints" not in tables:
            return []
        has_writes = "writes" in tables
        write_columns = (
            {row[1] for row in conn.execute("PRAGMA table_info(writes)")}
            if has_writes
            else set()
        )
        task_path = "task_path" if "task_path" in write_columns else "''"

        latest = conn.execute(
            """
            SELECT c.thread_id, c.checkpoint_ns, c.checkpoint_id,
                   c.parent_checkpoint_id, c.type, c.checkpoint, c.metadata
            FROM checkpoints c
            JOIN (
                SELECT thread_id, checkpoint_ns, MAX(checkpoint_id) AS latest_id
                FROM checkpoints GROUP BY thread_id, checkpoint_ns
            ) l ON l.thread_id = c.thread_id
               AND l.checkpoint_ns = c.checkpoint_ns
               AND l.latest_id = c.checkpoint_id
            ORDER BY c.thread_id, c.checkpoint_ns
            """
        ).fetchall()

        threads: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []
        for thread_id, ns, checkpoint_id, parent_id, type_, blob, metadata in latest:
            checkpoint_row = {
                "thread_id": str(thread_id),
                "checkpoint_ns": ns or "",
                "checkpoint_id": str(checkpoint_id),
                "parent_checkpoint_id": parent_id,
                "type": type_ or "msgpack",
                "checkpoint": encode_blob(_as_bytes(blob)) or "",
                "metadata": _as_text(metadata),
            }
            write_rows: List[Dict[str, Any]] = []
            if has_writes:
                for task_id, channel, wtype, value, wpath, idx in conn.execute(
                    f"SELECT task_id, channel, type, value, {task_path}, idx "
                    "FROM writes WHERE thread_id = ? AND checkpoint_ns = ? "
                    "AND checkpoint_id = ?",
                    (thread_id, ns, checkpoint_id),
                ):
                    write_rows.append(
                        {
                            "thread_id": str(thread_id),
                            "checkpoint_ns": ns or "",
                            "checkpoint_id": str(checkpoint_id),
                            "task_id": str(task_id),
                            "task_path": wpath or "",
                            "idx": int(idx),
                            "channel": str(channel),
                            "type": wtype,
                            "value": encode_blob(_as_bytes(value)),
                        }
                    )
            threads.append((checkpoint_row, write_rows))
        return threads
    finally:
        conn.close()


def _migrated_name(path: str) -> str:
    target = path + MIGRATED_SUFFIX
    if os.path.exists(target):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        target = f"{path}{MIGRATED_SUFFIX}.{stamp}"
    return target


async def migrate_sqlite_checkpoints(
    path: str = LANGGRAPH_CHECKPOINT_FILE,
    store: Optional[CheckpointStore] = None,
) -> CheckpointImportResult:
    """Copy legacy SQLite chat threads into the checkpoint store, once."""
    if not os.path.isfile(path):
        return CheckpointImportResult(status="no_file")

    store = store or SurrealCheckpointStore()
    try:
        threads = await asyncio.to_thread(read_legacy_threads, path)
    except sqlite3.Error as e:
        # Not a checkpoint database (or damaged): leave it exactly where it is.
        logger.error(f"Could not read legacy chat history at {path}: {e}")
        return CheckpointImportResult(status="unreadable", errors=[str(e)])

    result = CheckpointImportResult(
        status="empty" if not threads else "imported", threads_found=len(threads)
    )
    for checkpoint_row, write_rows in threads:
        thread_id = checkpoint_row["thread_id"]
        try:
            current = await store.get_checkpoint(
                thread_id, checkpoint_row["checkpoint_ns"], None
            )
            if current and current["checkpoint_id"] >= checkpoint_row["checkpoint_id"]:
                # Imported on an earlier run, or the thread has moved on since.
                result.threads_skipped += 1
                continue
            # keep=0: an import never prunes what is already there.
            await store.upsert_checkpoint(checkpoint_row, 0)
            await store.upsert_writes(write_rows, True)
            result.threads_imported += 1
            result.writes_imported += len(write_rows)
        except Exception as e:
            result.threads_failed += 1
            result.errors.append(f"{thread_id}: {e}")
            logger.error(f"Could not import chat thread {thread_id}: {e}")

    if result.threads_failed:
        result.status = "partial"
        return result

    target = _migrated_name(path)
    try:
        os.replace(path, target)
        result.renamed_to = target
    except OSError as e:
        # Read-only volume, for instance. The import itself is done and a
        # re-run only skips, so this is a warning, not a failure.
        logger.warning(f"Imported chat history but could not rename {path}: {e}")
        result.errors.append(f"rename: {e}")
    return result


async def import_legacy_chat_history() -> Optional[CheckpointImportResult]:
    """Startup hook: run the import and log the outcome. Never raises."""
    try:
        result = await migrate_sqlite_checkpoints()
    except Exception as e:
        logger.error(f"Legacy chat history import failed: {e}")
        logger.exception(e)
        return None
    if result.status == "no_file":
        return result
    if result.status == "imported":
        logger.success(
            f"Imported {result.threads_imported} chat thread(s) from the legacy "
            f"SQLite store ({result.threads_skipped} already present). "
            f"The file was kept as {result.renamed_to}."
        )
    elif result.status == "empty":
        logger.info(
            "Legacy chat history file held no threads; "
            f"kept as {result.renamed_to or 'is'}."
        )
    elif result.status == "partial":
        logger.error(
            f"Imported {result.threads_imported} chat thread(s), "
            f"{result.threads_failed} failed; the SQLite file stays in place and "
            "the import runs again on the next start."
        )
    return result
