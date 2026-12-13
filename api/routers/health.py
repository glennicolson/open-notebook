"""
Detailed health: database, background worker and job queue.

`GET /health` (in api/main.py) stays a cheap, unauthenticated liveness probe
for Docker and load balancers. This endpoint answers the question users
actually have when "nothing happens": is the database up, is a worker
running, and are jobs waiting. It needs authentication like the rest of the
API and reads three small queries, each with a short timeout.

Endpoints:
- GET /health/detailed
"""

import asyncio
from datetime import datetime
from typing import Any, List, Literal, Optional

from fastapi import APIRouter
from loguru import logger
from pydantic import BaseModel, Field

from api.routers.config import check_database_health
from open_notebook.database.repository import repo_query
from open_notebook.utils.worker_heartbeat import STALE_AFTER_SECONDS

router = APIRouter(prefix="/health", tags=["health"])

QUERY_TIMEOUT_SECONDS = 2.0

# A job may wait this long with no worker before the UI is told about it, so a
# worker that is still starting does not raise a warning.
QUEUE_GRACE_SECONDS = 30


class DatabaseHealth(BaseModel):
    status: Literal["online", "offline"]


class WorkerHealth(BaseModel):
    alive: bool = Field(
        ..., description="A heartbeat newer than stale_after_seconds exists"
    )
    last_seen: Optional[datetime] = Field(
        None, description="Newest heartbeat; null when no worker ever reported"
    )
    heartbeat_age_seconds: Optional[int] = None
    stale_after_seconds: int = STALE_AFTER_SECONDS
    hostname: Optional[str] = None
    pid: Optional[int] = None


class JobQueueHealth(BaseModel):
    queued: int = Field(0, description="Jobs waiting for a worker (status 'new')")
    running: int = 0
    oldest_queued_age_seconds: Optional[int] = None


class DetailedHealthResponse(BaseModel):
    status: Literal["ok", "degraded", "down"] = Field(
        ...,
        description=(
            "down: database unreachable. degraded: no live worker. ok: otherwise"
        ),
    )
    database: DatabaseHealth
    worker: WorkerHealth
    jobs: JobQueueHealth
    worker_stalled: bool = Field(
        ...,
        description=(
            "Jobs have been queued for a while and no worker is running: "
            "they will not be processed until one starts"
        ),
    )


async def _query(sql: str) -> Optional[List[Any]]:
    """Run one health query; None when it fails or takes too long."""
    try:
        result = await asyncio.wait_for(repo_query(sql), QUERY_TIMEOUT_SECONDS)
        return result if isinstance(result, list) else []
    except Exception as e:
        logger.warning(f"Health query failed: {type(e).__name__}: {e}")
        return None


def _as_int(value: Any) -> Optional[int]:
    return int(value) if isinstance(value, (int, float)) else None


async def get_worker_health() -> WorkerHealth:
    rows = await _query(
        "SELECT hostname, pid, last_seen, "
        "duration::secs(time::now() - last_seen) AS age "
        "FROM worker_heartbeat ORDER BY last_seen DESC LIMIT 1"
    )
    if not rows or not isinstance(rows[0], dict):
        return WorkerHealth(alive=False)

    row = rows[0]
    age = _as_int(row.get("age"))
    last_seen = row.get("last_seen")
    return WorkerHealth(
        alive=age is not None and age <= STALE_AFTER_SECONDS,
        last_seen=last_seen if isinstance(last_seen, datetime) else None,
        heartbeat_age_seconds=age,
        hostname=row.get("hostname"),
        pid=_as_int(row.get("pid")),
    )


async def get_job_queue_health() -> JobQueueHealth:
    counts, oldest = await asyncio.gather(
        _query(
            "SELECT status, count() AS n FROM command "
            "WHERE status IN ['new', 'running'] GROUP BY status"
        ),
        _query(
            "SELECT created, duration::secs(time::now() - created) AS age "
            "FROM command WHERE status = 'new' ORDER BY created ASC LIMIT 1"
        ),
    )
    by_status = {
        row.get("status"): _as_int(row.get("n")) or 0
        for row in counts or []
        if isinstance(row, dict)
    }
    oldest_age = None
    if oldest and isinstance(oldest[0], dict):
        oldest_age = _as_int(oldest[0].get("age"))
    return JobQueueHealth(
        queued=by_status.get("new", 0),
        running=by_status.get("running", 0),
        oldest_queued_age_seconds=oldest_age,
    )


@router.get("/detailed", response_model=DetailedHealthResponse)
async def get_detailed_health() -> DetailedHealthResponse:
    """Database status, worker heartbeat and job queue depth."""
    database = await check_database_health()
    if database["status"] != "online":
        return DetailedHealthResponse(
            status="down",
            database=DatabaseHealth(status="offline"),
            worker=WorkerHealth(alive=False),
            jobs=JobQueueHealth(),
            worker_stalled=False,
        )

    worker, jobs = await asyncio.gather(get_worker_health(), get_job_queue_health())
    waited = jobs.oldest_queued_age_seconds
    worker_stalled = (
        not worker.alive
        and jobs.queued > 0
        and (waited is None or waited >= QUEUE_GRACE_SECONDS)
    )
    return DetailedHealthResponse(
        status="ok" if worker.alive else "degraded",
        database=DatabaseHealth(status="online"),
        worker=worker,
        jobs=jobs,
        worker_stalled=worker_stalled,
    )
