"""Heartbeat written by the background worker.

Source processing, embeddings and podcasts are jobs in the `command` table.
Without a running worker they queue forever and nothing in the UI says why.
The worker therefore upserts one `worker_heartbeat` row per process every few
seconds, and `GET /api/health/detailed` reads the newest one.

The worker is `surreal-commands-worker --import-modules commands`: it imports
`commands/__init__.py` before it starts its own event loop, so the heartbeat
runs in a daemon thread with a loop of its own. It shows that the worker
process is up and can reach the database; it does not prove that a particular
job is making progress.
"""

import asyncio
import os
import re
import socket
import sys
import threading
from typing import Optional

from loguru import logger

from open_notebook.database.repository import repo_query

# How often the worker writes, and how old the newest heartbeat may be before
# the API reports the worker as not running (four missed beats).
HEARTBEAT_INTERVAL_SECONDS = 15
STALE_AFTER_SECONDS = 60

WORKER_EXECUTABLE = "surreal-commands-worker"

_thread: Optional[threading.Thread] = None
_thread_lock = threading.Lock()


def is_worker_process(argv0: Optional[str] = None) -> bool:
    """Whether this process was started as the surreal-commands worker."""
    program = sys.argv[0] if argv0 is None else argv0
    return os.path.basename(program or "").startswith(WORKER_EXECUTABLE)


def heartbeat_enabled() -> bool:
    """
    Whether importing `commands` should start the heartbeat.

    By default only inside the worker process (the API and the tests import
    `commands` too). `OPEN_NOTEBOOK_WORKER_HEARTBEAT=true` forces it on for a
    worker started under another executable name; `false` turns it off.
    """
    override = os.environ.get("OPEN_NOTEBOOK_WORKER_HEARTBEAT", "").strip().lower()
    if override in ("1", "true", "yes", "on"):
        return True
    if override in ("0", "false", "no", "off"):
        return False
    return is_worker_process()


def worker_id() -> str:
    """Record id for this worker process: one row per host and pid."""
    raw = f"{socket.gethostname()}_{os.getpid()}"
    return re.sub(r"[^A-Za-z0-9_]", "_", raw)


async def write_heartbeat() -> None:
    """Record that this worker process is alive now."""
    await repo_query(
        "UPSERT type::thing('worker_heartbeat', $id) "
        "SET hostname = $hostname, pid = $pid, last_seen = time::now() "
        "RETURN NONE",
        {"id": worker_id(), "hostname": socket.gethostname(), "pid": os.getpid()},
    )


async def prune_old_heartbeats() -> None:
    """Drop rows left behind by worker processes that stopped long ago."""
    await repo_query(
        "DELETE worker_heartbeat WHERE last_seen < time::now() - 1d RETURN NONE"
    )


async def heartbeat_loop(
    stop: threading.Event, interval: float = HEARTBEAT_INTERVAL_SECONDS
) -> None:
    """Write a heartbeat every `interval` seconds until `stop` is set.

    A failed write is logged and retried on the next beat: the database may
    not be up yet, or may restart, and the worker must outlive both.
    """
    pruned = False
    failing = False
    while not stop.is_set():
        try:
            await write_heartbeat()
            if not pruned:
                await prune_old_heartbeats()
                pruned = True
            if failing:
                logger.info("Worker heartbeat recovered")
                failing = False
        except Exception as e:
            # Warn once per outage, not every 15 seconds.
            if not failing:
                logger.warning(f"Worker heartbeat failed (will keep trying): {e}")
                failing = True
        await asyncio.to_thread(stop.wait, interval)


def start_worker_heartbeat(
    interval: float = HEARTBEAT_INTERVAL_SECONDS,
    stop: Optional[threading.Event] = None,
) -> threading.Thread:
    """Start the heartbeat thread once per process and return it."""
    global _thread
    with _thread_lock:
        if _thread is not None and _thread.is_alive():
            return _thread
        stop_event = stop or threading.Event()
        _thread = threading.Thread(
            target=lambda: asyncio.run(heartbeat_loop(stop_event, interval)),
            name="worker-heartbeat",
            daemon=True,
        )
        _thread.start()
        logger.info(f"Worker heartbeat started (every {interval:g}s)")
        return _thread
