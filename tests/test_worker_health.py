"""Worker heartbeat and GET /api/health/detailed.

Runs against an embedded SurrealDB with migration 30 applied, so the
SurrealQL in the heartbeat module and the health router is exercised for real.
"""

import asyncio
import os
import socket
import threading
from typing import Any, AsyncIterator, Optional

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from surrealdb import AsyncSurreal

from api.routers import health as health_router
from open_notebook.database.async_migrate import AsyncMigrationManager
from open_notebook.database.repository import parse_record_ids
from open_notebook.utils import worker_heartbeat

# Migration 30 is index 29.
MIGRATION_30 = 29


@pytest_asyncio.fixture
async def db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    """An embedded database with the worker_heartbeat table."""
    manager = AsyncMigrationManager()
    conn: Any
    async with AsyncSurreal("mem://") as conn:
        await conn.use("worker_health", "test")
        await conn.query(manager.up_migrations[MIGRATION_30].sql)

        async def fake_repo_query(query: str, vars: Optional[dict] = None) -> Any:
            return parse_record_ids(await conn.query(query, vars))

        async def online() -> dict:
            return {"status": "online"}

        monkeypatch.setattr(worker_heartbeat, "repo_query", fake_repo_query)
        monkeypatch.setattr(health_router, "repo_query", fake_repo_query)
        monkeypatch.setattr(health_router, "check_database_health", online)
        yield conn


@pytest_asyncio.fixture
async def client(db: Any) -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    app.include_router(health_router.router, prefix="/api")
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _queue_job(db: Any, status: str, age: str) -> None:
    await db.query(
        f"CREATE command SET status = $status, created = time::now() - {age}",
        {"status": status},
    )


async def _old_heartbeat(db: Any, age: str) -> None:
    await db.query(
        "UPSERT type::thing('worker_heartbeat', 'gone') SET hostname = 'old-host', "
        f"pid = 1, last_seen = time::now() - {age}"
    )


class TestWorkerDetection:
    @pytest.mark.parametrize(
        "argv0,expected",
        [
            ("/app/.venv/bin/surreal-commands-worker", True),
            ("surreal-commands-worker", True),
            ("surreal-commands-worker.exe", True),
            ("/app/.venv/bin/uvicorn", False),
            ("/app/.venv/bin/pytest", False),
            ("run_api.py", False),
            ("", False),
        ],
    )
    def test_worker_is_recognised_by_its_executable(
        self, argv0: str, expected: bool
    ) -> None:
        assert worker_heartbeat.is_worker_process(argv0) is expected

    def test_heartbeat_is_off_outside_the_worker(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPEN_NOTEBOOK_WORKER_HEARTBEAT", raising=False)
        # This test process is pytest, not the worker.
        assert worker_heartbeat.heartbeat_enabled() is False

    def test_heartbeat_is_on_inside_the_worker(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPEN_NOTEBOOK_WORKER_HEARTBEAT", raising=False)
        monkeypatch.setattr(
            worker_heartbeat.sys, "argv", ["/app/.venv/bin/surreal-commands-worker"]
        )
        assert worker_heartbeat.heartbeat_enabled() is True

    @pytest.mark.parametrize(
        "value,argv0,expected",
        [
            ("true", "/usr/bin/python", True),
            ("1", "/usr/bin/python", True),
            ("false", "/app/.venv/bin/surreal-commands-worker", False),
            ("0", "/app/.venv/bin/surreal-commands-worker", False),
            ("", "/app/.venv/bin/surreal-commands-worker", True),
            ("nonsense", "/usr/bin/python", False),
        ],
    )
    def test_env_override(
        self, monkeypatch: pytest.MonkeyPatch, value: str, argv0: str, expected: bool
    ) -> None:
        monkeypatch.setenv("OPEN_NOTEBOOK_WORKER_HEARTBEAT", value)
        monkeypatch.setattr(worker_heartbeat.sys, "argv", [argv0])
        assert worker_heartbeat.heartbeat_enabled() is expected

    def test_importing_commands_in_tests_starts_no_thread(self) -> None:
        import commands  # noqa: F401

        assert not any(t.name == "worker-heartbeat" for t in threading.enumerate())

    def test_worker_id_is_a_plain_record_id(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(socket, "gethostname", lambda: "my-host.local")
        assert worker_heartbeat.worker_id() == f"my_host_local_{os.getpid()}"


class TestHeartbeatWrites:
    @pytest.mark.asyncio
    async def test_write_creates_then_updates_one_row(self, db: Any) -> None:
        await worker_heartbeat.write_heartbeat()
        first = parse_record_ids(await db.query("SELECT * FROM worker_heartbeat"))
        assert len(first) == 1
        assert first[0]["hostname"] == socket.gethostname()
        assert first[0]["pid"] == os.getpid()

        await asyncio.sleep(0.01)
        await worker_heartbeat.write_heartbeat()
        second = parse_record_ids(await db.query("SELECT * FROM worker_heartbeat"))
        assert len(second) == 1
        assert second[0]["last_seen"] > first[0]["last_seen"]
        assert second[0]["started"] == first[0]["started"]

    @pytest.mark.asyncio
    async def test_prune_removes_only_long_dead_workers(self, db: Any) -> None:
        await worker_heartbeat.write_heartbeat()
        await _old_heartbeat(db, "2d")

        await worker_heartbeat.prune_old_heartbeats()

        rows = parse_record_ids(await db.query("SELECT * FROM worker_heartbeat"))
        assert [row["pid"] for row in rows] == [os.getpid()]

    @pytest.mark.asyncio
    async def test_loop_beats_until_stopped(self, db: Any) -> None:
        stop = threading.Event()
        task = asyncio.create_task(worker_heartbeat.heartbeat_loop(stop, 0.01))
        try:
            for _ in range(200):
                rows = parse_record_ids(
                    await db.query("SELECT * FROM worker_heartbeat")
                )
                if rows:
                    break
                await asyncio.sleep(0.01)
            assert rows, "the loop never wrote a heartbeat"
        finally:
            stop.set()
            await asyncio.wait_for(task, 5)

    @pytest.mark.asyncio
    async def test_loop_survives_a_database_outage(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = 0
        stop = threading.Event()

        async def flaky(query: str, vars: Optional[dict] = None) -> Any:
            nonlocal calls
            calls += 1
            if calls <= 2:
                raise ConnectionError("database is restarting")
            if calls >= 5:
                stop.set()
            return []

        monkeypatch.setattr(worker_heartbeat, "repo_query", flaky)

        await asyncio.wait_for(worker_heartbeat.heartbeat_loop(stop, 0.001), 5)

        assert calls >= 5

    def test_thread_runs_its_own_event_loop(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        beats = threading.Event()
        stop = threading.Event()

        async def record(query: str, vars: Optional[dict] = None) -> Any:
            beats.set()
            return []

        monkeypatch.setattr(worker_heartbeat, "repo_query", record)
        monkeypatch.setattr(worker_heartbeat, "_thread", None)

        thread = worker_heartbeat.start_worker_heartbeat(0.01, stop)
        try:
            assert thread.daemon is True
            assert beats.wait(5), "no heartbeat from the thread"
            # A second call reuses the running thread.
            assert worker_heartbeat.start_worker_heartbeat(0.01, stop) is thread
        finally:
            stop.set()
            thread.join(5)
        assert not thread.is_alive()


class TestDetailedHealth:
    @pytest.mark.asyncio
    async def test_idle_install_without_a_worker(self, client: AsyncClient) -> None:
        response = await client.get("/api/health/detailed")

        assert response.status_code == 200
        assert response.json() == {
            "status": "degraded",
            "database": {"status": "online"},
            "worker": {
                "alive": False,
                "last_seen": None,
                "heartbeat_age_seconds": None,
                "stale_after_seconds": 60,
                "hostname": None,
                "pid": None,
            },
            "jobs": {"queued": 0, "running": 0, "oldest_queued_age_seconds": None},
            "worker_stalled": False,
        }

    @pytest.mark.asyncio
    async def test_live_worker(self, client: AsyncClient, db: Any) -> None:
        await worker_heartbeat.write_heartbeat()
        await _queue_job(db, "new", "5m")
        await _queue_job(db, "running", "1m")
        await _queue_job(db, "completed", "1h")

        body = (await client.get("/api/health/detailed")).json()

        assert body["status"] == "ok"
        assert body["worker"]["alive"] is True
        assert body["worker"]["hostname"] == socket.gethostname()
        assert body["worker"]["pid"] == os.getpid()
        assert body["worker"]["heartbeat_age_seconds"] <= 5
        assert body["worker"]["last_seen"] is not None
        assert body["jobs"]["queued"] == 1
        assert body["jobs"]["running"] == 1
        assert 295 <= body["jobs"]["oldest_queued_age_seconds"] <= 310
        # A worker is running, so a backlog is not a stall.
        assert body["worker_stalled"] is False

    @pytest.mark.asyncio
    async def test_queued_jobs_and_no_worker_is_a_stall(
        self, client: AsyncClient, db: Any
    ) -> None:
        await _queue_job(db, "new", "10m")
        await _queue_job(db, "new", "2m")

        body = (await client.get("/api/health/detailed")).json()

        assert body["status"] == "degraded"
        assert body["worker"]["alive"] is False
        assert body["jobs"]["queued"] == 2
        assert 595 <= body["jobs"]["oldest_queued_age_seconds"] <= 610
        assert body["worker_stalled"] is True

    @pytest.mark.asyncio
    async def test_stale_heartbeat_counts_as_no_worker(
        self, client: AsyncClient, db: Any
    ) -> None:
        await _old_heartbeat(db, "5m")
        await _queue_job(db, "new", "4m")

        body = (await client.get("/api/health/detailed")).json()

        assert body["worker"]["alive"] is False
        assert body["worker"]["hostname"] == "old-host"
        assert 295 <= body["worker"]["heartbeat_age_seconds"] <= 310
        assert body["worker_stalled"] is True

    @pytest.mark.asyncio
    async def test_newest_heartbeat_wins(self, client: AsyncClient, db: Any) -> None:
        await _old_heartbeat(db, "5m")
        await worker_heartbeat.write_heartbeat()

        body = (await client.get("/api/health/detailed")).json()

        assert body["worker"]["alive"] is True
        assert body["worker"]["pid"] == os.getpid()

    @pytest.mark.asyncio
    async def test_a_job_queued_seconds_ago_is_not_a_stall_yet(
        self, client: AsyncClient, db: Any
    ) -> None:
        # The worker may still be starting.
        await _queue_job(db, "new", "5s")

        body = (await client.get("/api/health/detailed")).json()

        assert body["jobs"]["queued"] == 1
        assert body["worker_stalled"] is False

    @pytest.mark.asyncio
    async def test_database_down(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def offline() -> dict:
            return {"status": "offline", "error": "ws://secret-host:8000 refused"}

        async def must_not_run(query: str, vars: Optional[dict] = None) -> Any:
            raise AssertionError("no queries when the database is down")

        monkeypatch.setattr(health_router, "check_database_health", offline)
        monkeypatch.setattr(health_router, "repo_query", must_not_run)

        response = await client.get("/api/health/detailed")

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "down"
        assert body["database"] == {"status": "offline"}
        assert body["worker"]["alive"] is False
        assert body["worker_stalled"] is False
        # Connection details stay in the log.
        assert "secret-host" not in response.text

    @pytest.mark.asyncio
    async def test_a_failing_query_degrades_instead_of_erroring(
        self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def broken(query: str, vars: Optional[dict] = None) -> Any:
            raise RuntimeError("table scan failed")

        monkeypatch.setattr(health_router, "repo_query", broken)

        response = await client.get("/api/health/detailed")

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "degraded"
        assert body["jobs"] == {
            "queued": 0,
            "running": 0,
            "oldest_queued_age_seconds": None,
        }
        assert body["worker_stalled"] is False


class TestRegistration:
    def test_detailed_health_is_registered_and_needs_auth(self) -> None:
        from api.main import app

        paths = {getattr(route, "path", "") for route in app.routes}
        assert "/api/health/detailed" in paths
        assert "/health" in paths

        middleware = next(
            m
            for m in app.user_middleware
            if getattr(m.cls, "__name__", "") == "PasswordAuthMiddleware"
        )
        excluded: Any = middleware.kwargs["excluded_paths"]
        assert "/health" in excluded
        assert "/api/health/detailed" not in excluded

    def test_plain_health_stays_cheap(self) -> None:
        from fastapi.testclient import TestClient

        from api.main import app

        assert TestClient(app).get("/health").json() == {"status": "healthy"}
