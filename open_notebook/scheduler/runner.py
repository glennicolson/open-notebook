"""The scheduler loop (ADR-023).

Every ``OPEN_NOTEBOOK_SCHEDULER_INTERVAL`` seconds (default 30) the loop reads
the due rows of the ``schedule`` table, claims each one (see ``store.claim``)
and submits the matching background command. The work itself runs as an
ordinary surreal-commands job with that command's retry rules; the loop only
decides *when*.

Where it runs is set by ``OPEN_NOTEBOOK_SCHEDULER``:

- ``worker`` (default): a daemon thread inside the surreal-commands worker
  process, started when the worker imports the ``commands`` package.
- ``api``: an asyncio task in the API process (for setups that run the worker
  somewhere it can't be changed).
- ``off``: nowhere. Watchers and briefings then only run from "Run now".
"""

import asyncio
import os
import socket
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional

from loguru import logger

from open_notebook.scheduler import store

DEFAULT_INTERVAL_SECONDS = 30
MIN_INTERVAL_SECONDS = 5

# kind -> (command name, argument name that receives the schedule's target)
SCHEDULED_COMMANDS: Dict[str, tuple[str, str]] = {
    "watcher": ("run_watcher", "watcher_id"),
    "briefing": ("run_briefing", "briefing_id"),
    "connector_sync": ("run_connector_sync", "sync_id"),
    "resync": ("resync_notebook", "notebook_id"),
    "research": ("run_scheduled_research", "schedule_id"),
}

Dispatcher = Callable[[Dict[str, Any]], Awaitable[None]]


def scheduler_mode() -> str:
    mode = (os.getenv("OPEN_NOTEBOOK_SCHEDULER") or "worker").strip().lower()
    return mode if mode in ("worker", "api", "off") else "worker"


def scheduler_interval() -> float:
    raw = (os.getenv("OPEN_NOTEBOOK_SCHEDULER_INTERVAL") or "").strip()
    try:
        value = float(raw) if raw else float(DEFAULT_INTERVAL_SECONDS)
    except ValueError:
        value = float(DEFAULT_INTERVAL_SECONDS)
    return max(float(MIN_INTERVAL_SECONDS), value)


def default_owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


async def submit_scheduled_command(schedule: Dict[str, Any]) -> None:
    """Default dispatcher: queue the command that belongs to a schedule."""
    kind = str(schedule.get("kind"))
    if kind not in SCHEDULED_COMMANDS:
        raise ValueError(f"No command is registered for schedule kind '{kind}'")
    command_name, argument = SCHEDULED_COMMANDS[kind]

    from surreal_commands import submit_command

    # submit_command is synchronous (its own blocking DB client).
    await asyncio.to_thread(
        submit_command,
        "open_notebook",
        command_name,
        {argument: str(schedule["target"]), "trigger": "schedule"},
    )


async def tick(
    owner: Optional[str] = None,
    now: Optional[datetime] = None,
    dispatch: Dispatcher = submit_scheduled_command,
) -> int:
    """Run one pass: claim every due schedule and dispatch it.

    Returns how many schedules this process claimed. A dispatch failure is
    recorded on the schedule and does not stop the pass; the schedule keeps
    its (already advanced) next run time.
    """
    owner = owner or default_owner()
    now = now or store.utcnow()
    claimed = 0
    for schedule in await store.list_due(now):
        row = await store.claim(schedule, owner, now)
        if row is None:
            continue
        claimed += 1
        try:
            await dispatch(row)
        except Exception as e:
            logger.error(
                f"Scheduled {row.get('kind')} {row.get('target')} was not "
                f"submitted: {e}"
            )
            await store.record_schedule_error(str(row["id"]), str(e))
    return claimed


async def run_forever(
    stop: Optional[asyncio.Event] = None,
    interval: Optional[float] = None,
    owner: Optional[str] = None,
) -> None:
    """Tick until cancelled (or until ``stop`` is set)."""
    interval = interval if interval is not None else scheduler_interval()
    owner = owner or default_owner()
    logger.info(f"Scheduler loop started ({owner}, every {interval:g}s)")
    while stop is None or not stop.is_set():
        try:
            await tick(owner=owner)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # The database being briefly unreachable must not end the loop.
            logger.warning(f"Scheduler tick failed: {e}")
        try:
            if stop is None:
                await asyncio.sleep(interval)
            else:
                await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass


def is_worker_process(argv0: Optional[str] = None) -> bool:
    """Whether this process is the surreal-commands worker."""
    name = Path(argv0 if argv0 is not None else (sys.argv[0] or "")).name
    return name.startswith("surreal-commands-worker")


_worker_thread: Optional[threading.Thread] = None


def start_in_worker_process() -> bool:
    """Start the loop in a daemon thread, if this is the worker and mode says so.

    Called when the ``commands`` package is imported. The worker owns its
    event loop (``asyncio.run`` inside surreal-commands), so the scheduler
    gets a thread with a loop of its own; every database call opens its own
    connection, so nothing is shared between the two loops.
    """
    global _worker_thread
    if scheduler_mode() != "worker" or not is_worker_process():
        return False
    if _worker_thread is not None and _worker_thread.is_alive():
        return True

    def _run() -> None:
        try:
            asyncio.run(run_forever())
        except Exception as e:  # pragma: no cover - last resort
            logger.error(f"Scheduler thread stopped: {e}")

    _worker_thread = threading.Thread(
        target=_run, name="open-notebook-scheduler", daemon=True
    )
    _worker_thread.start()
    return True


def start_api_task() -> Optional["asyncio.Task[None]"]:
    """Start the loop as a task in the API process when mode is ``api``."""
    if scheduler_mode() != "api":
        return None
    return asyncio.create_task(run_forever(), name="open-notebook-scheduler")
