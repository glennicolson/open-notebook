"""Scheduler claim against a real SurrealDB (opt-in).

The unit tests in test_scheduler.py use an in-memory stand-in for the
``schedule`` table. This one checks the property that stand-in assumes: that
SurrealDB lets exactly one of several concurrent claims win.

Runs only when OPEN_NOTEBOOK_TEST_SURREAL_URL points at a throwaway database
that already has the migrations applied, e.g.

    docker run --rm -d -p 127.0.0.1:8025:8000 surrealdb/surrealdb:v2 \
        start --user root --pass root memory
    OPEN_NOTEBOOK_TEST_SURREAL_URL=ws://127.0.0.1:8025/rpc uv run pytest \
        tests/test_scheduler_live_claim.py
"""

import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

LIVE_URL = os.getenv("OPEN_NOTEBOOK_TEST_SURREAL_URL")

pytestmark = pytest.mark.skipif(
    not LIVE_URL, reason="OPEN_NOTEBOOK_TEST_SURREAL_URL is not set"
)


@pytest.fixture
def live_db(monkeypatch):
    monkeypatch.setenv("SURREAL_URL", LIVE_URL or "")
    monkeypatch.setenv(
        "SURREAL_USER", os.getenv("OPEN_NOTEBOOK_TEST_SURREAL_USER", "root")
    )
    monkeypatch.setenv(
        "SURREAL_PASSWORD", os.getenv("OPEN_NOTEBOOK_TEST_SURREAL_PASSWORD", "root")
    )
    monkeypatch.setenv("SURREAL_NAMESPACE", f"sched_{uuid.uuid4().hex[:10]}")
    monkeypatch.setenv("SURREAL_DATABASE", "test")


@pytest.mark.asyncio
async def test_only_one_concurrent_claim_wins_and_downtime_runs_once(live_db):
    from open_notebook.database.async_migrate import AsyncMigrationManager
    from open_notebook.scheduler import runner, store

    await AsyncMigrationManager().run_migration_up()

    now = datetime.now(timezone.utc)
    # Created three days ago with a one-hour interval: 72 slots were missed.
    await store.upsert_schedule(
        "watcher",
        "watcher:live",
        {"kind": "interval", "minutes": 60},
        now=now - timedelta(days=3),
    )

    due = await store.list_due(now)
    assert len(due) == 1

    # Twelve "processes" read the same due row and race to claim it.
    results = await asyncio.gather(
        *[store.claim(due[0], f"proc-{i}", now) for i in range(12)]
    )
    winners = [row for row in results if row is not None]
    assert len(winners) == 1

    # Catch-up-once: the next run is one interval from now, not 71 more runs.
    after = await store.get_schedule_for("watcher:live")
    assert after is not None
    assert after["next_run_at"] > now
    assert await store.list_due(now) == []

    # The loop's own tick finds nothing left to do.
    dispatched = []

    async def dispatch(row):
        dispatched.append(row)

    assert await runner.tick(owner="proc-x", now=now, dispatch=dispatch) == 0
    assert dispatched == []

    # Two full ticks racing on a fresh due row dispatch it exactly once.
    await store.upsert_schedule(
        "briefing",
        "briefing:live",
        {"kind": "daily", "time": "07:00"},
        tz_name="Europe/London",
        now=now - timedelta(days=2),
    )
    counts = await asyncio.gather(
        runner.tick(owner="a", now=now, dispatch=dispatch),
        runner.tick(owner="b", now=now, dispatch=dispatch),
    )
    assert sum(counts) == 1
    assert [row["target"] for row in dispatched] == ["briefing:live"]
