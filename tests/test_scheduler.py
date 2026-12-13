"""Scheduler: next-run arithmetic, claiming, catch-up-once, the tick loop.

The ``schedule`` table is replaced by an in-memory stand-in that applies the
same compare-and-set rule as the real UPDATE. That SurrealDB honours the rule
under real concurrency is checked by test_scheduler_live_claim.py.
"""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from open_notebook.scheduler import runner, store
from open_notebook.scheduler.spec import next_run_after, validate_spec

UTC = timezone.utc


class TestSpec:
    def test_interval_runs_one_interval_after_now(self):
        now = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
        nxt = next_run_after({"kind": "interval", "minutes": 90}, "UTC", now)
        assert nxt == now + timedelta(minutes=90)

    def test_daily_uses_the_wall_clock_of_the_timezone(self):
        spec = {"kind": "daily", "time": "07:30"}
        # 05:00 UTC is 06:00 in Paris (winter): today's 07:30 is still ahead.
        now = datetime(2026, 1, 10, 5, 0, tzinfo=UTC)
        assert next_run_after(spec, "Europe/Paris", now) == datetime(
            2026, 1, 10, 6, 30, tzinfo=UTC
        )
        # At 07:00 UTC it is 08:00 in Paris: next is tomorrow.
        later = datetime(2026, 1, 10, 7, 0, tzinfo=UTC)
        assert next_run_after(spec, "Europe/Paris", later) == datetime(
            2026, 1, 11, 6, 30, tzinfo=UTC
        )

    def test_daily_stays_at_the_same_local_time_across_dst(self):
        spec = {"kind": "daily", "time": "07:30"}
        # Europe/Paris switches to summer time on 2026-03-29.
        before = next_run_after(
            spec, "Europe/Paris", datetime(2026, 3, 27, 12, tzinfo=UTC)
        )
        after = next_run_after(
            spec, "Europe/Paris", datetime(2026, 3, 29, 12, tzinfo=UTC)
        )
        assert before == datetime(2026, 3, 28, 6, 30, tzinfo=UTC)  # UTC+1
        assert after == datetime(2026, 3, 30, 5, 30, tzinfo=UTC)  # UTC+2

    def test_weekly_picks_the_right_weekday(self):
        spec = {"kind": "weekly", "weekday": 0, "time": "09:00"}  # Monday
        # 2026-01-07 is a Wednesday.
        nxt = next_run_after(spec, "UTC", datetime(2026, 1, 7, 10, tzinfo=UTC))
        assert nxt == datetime(2026, 1, 12, 9, 0, tzinfo=UTC)
        # On the Monday itself before 09:00 it runs the same day.
        same = next_run_after(spec, "UTC", datetime(2026, 1, 12, 8, tzinfo=UTC))
        assert same == datetime(2026, 1, 12, 9, 0, tzinfo=UTC)
        # Exactly at 09:00 the next one is a week later (strictly after).
        week = next_run_after(spec, "UTC", datetime(2026, 1, 12, 9, tzinfo=UTC))
        assert week == datetime(2026, 1, 19, 9, 0, tzinfo=UTC)

    def test_naive_datetimes_are_treated_as_utc(self):
        nxt = next_run_after(
            {"kind": "interval", "minutes": 5}, "UTC", datetime(2026, 1, 1)
        )
        assert nxt == datetime(2026, 1, 1, 0, 5, tzinfo=UTC)

    @pytest.mark.parametrize(
        "spec,tz",
        [
            ({"kind": "interval", "minutes": 1}, "UTC"),
            ({"kind": "interval", "minutes": "soon"}, "UTC"),
            ({"kind": "daily", "time": "25:00"}, "UTC"),
            ({"kind": "daily", "time": "7am"}, "UTC"),
            ({"kind": "weekly", "weekday": 7, "time": "07:00"}, "UTC"),
            ({"kind": "cron", "expr": "* * * * *"}, "UTC"),
            ({"kind": "daily", "time": "07:00"}, "Mars/Olympus"),
        ],
    )
    def test_invalid_specs_are_rejected(self, spec, tz):
        with pytest.raises(ValueError):
            validate_spec(spec, tz)


class FakeScheduleTable:
    """Stand-in for the schedule table with the real claim semantics."""

    def __init__(self):
        self.rows = {}

    def add(self, target, spec, next_run_at, kind="watcher", tz="UTC", enabled=True):
        row = {
            "id": f"schedule:s{len(self.rows) + 1}",
            "kind": kind,
            "target": target,
            "spec": spec,
            "timezone": tz,
            "enabled": enabled,
            "next_run_at": next_run_at,
            "claim_seq": 0,
            "last_error": None,
        }
        self.rows[row["id"]] = row
        return row

    async def query(self, query, params=None):
        params = params or {}
        await asyncio.sleep(0)  # let concurrent claimers interleave
        if query.startswith("SELECT * FROM schedule WHERE enabled = true"):
            due = [
                dict(row)
                for row in self.rows.values()
                if row["enabled"]
                and row["next_run_at"] is not None
                and row["next_run_at"] <= params["now"]
            ]
            return sorted(due, key=lambda row: row["next_run_at"])
        if query.startswith("UPDATE $id SET claim_seq += 1"):
            row = self.rows.get(str(params["id"]))
            if not row or row["claim_seq"] != params["seq"] or not row["enabled"]:
                return []
            row.update(
                claim_seq=row["claim_seq"] + 1,
                claimed_by=params["owner"],
                last_run_at=params["now"],
                next_run_at=params["next_run_at"],
                last_error=None,
            )
            return [dict(row)]
        if query.startswith("UPDATE $id SET enabled = false"):
            self.rows[str(params["id"])].update(
                enabled=False, last_error=params["error"]
            )
            return []
        if query.startswith("UPDATE $id SET last_error"):
            self.rows[str(params["id"])]["last_error"] = params["error"]
            return []
        raise AssertionError(f"unexpected query: {query}")


@pytest.fixture
def table(monkeypatch):
    fake = FakeScheduleTable()
    monkeypatch.setattr(store, "repo_query", fake.query)
    return fake


NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
HOURLY = {"kind": "interval", "minutes": 60}


class TestClaim:
    @pytest.mark.asyncio
    async def test_claim_uses_a_compare_and_set_on_claim_seq(self, monkeypatch):
        seen: dict = {}

        async def capture(query, params=None):
            seen["query"], seen["params"] = query, params
            return []

        monkeypatch.setattr(store, "repo_query", capture)
        row = {"id": "schedule:1", "spec": HOURLY, "timezone": "UTC", "claim_seq": 4}
        assert await store.claim(row, "me", NOW) is None
        assert "WHERE claim_seq = $seq AND enabled = true" in seen["query"]
        assert (
            "claim_seq += 1" in seen["query"]
            and "next_run_at = $next_run_at" in seen["query"]
        )
        assert seen["params"]["seq"] == 4
        assert seen["params"]["next_run_at"] == NOW + timedelta(hours=1)

    @pytest.mark.asyncio
    async def test_two_processes_cannot_claim_the_same_tick(self, table):
        table.add("watcher:1", HOURLY, NOW - timedelta(minutes=1))
        due = await store.list_due(NOW)
        results = await asyncio.gather(
            *[store.claim(dict(due[0]), f"proc-{i}", NOW) for i in range(8)]
        )
        assert sum(1 for row in results if row is not None) == 1

    @pytest.mark.asyncio
    async def test_a_transaction_conflict_counts_as_a_lost_claim(self, monkeypatch):
        async def conflict(query, params=None):
            raise RuntimeError(
                "Failed to commit transaction due to a read or write conflict"
            )

        monkeypatch.setattr(store, "repo_query", conflict)
        row = {"id": "schedule:1", "spec": HOURLY, "timezone": "UTC", "claim_seq": 0}
        assert await store.claim(row, "me", NOW) is None

    @pytest.mark.asyncio
    async def test_an_unschedulable_spec_is_parked_not_retried_forever(self, table):
        row = table.add("watcher:1", {"kind": "nonsense"}, NOW - timedelta(minutes=1))
        assert await store.claim(dict(row), "me", NOW) is None
        assert table.rows[row["id"]]["enabled"] is False
        assert await store.list_due(NOW) == []


class TestTick:
    @pytest.mark.asyncio
    async def test_due_schedules_are_dispatched_and_moved_forward(self, table):
        table.add("watcher:1", HOURLY, NOW - timedelta(minutes=5))
        table.add("watcher:2", HOURLY, NOW + timedelta(minutes=5))  # not due
        table.add("watcher:3", HOURLY, NOW - timedelta(minutes=5), enabled=False)
        dispatched: list = []

        async def dispatch(row):
            dispatched.append(row["target"])

        assert await runner.tick(owner="a", now=NOW, dispatch=dispatch) == 1
        assert dispatched == ["watcher:1"]
        assert await runner.tick(owner="a", now=NOW, dispatch=dispatch) == 0

    @pytest.mark.asyncio
    async def test_concurrent_ticks_dispatch_each_schedule_once(self, table):
        for index in range(5):
            table.add(f"watcher:{index}", HOURLY, NOW - timedelta(minutes=1))
        dispatched: list = []

        async def dispatch(row):
            dispatched.append(row["target"])

        counts = await asyncio.gather(
            *[runner.tick(owner=f"p{i}", now=NOW, dispatch=dispatch) for i in range(4)]
        )
        assert sum(counts) == 5
        assert sorted(dispatched) == [f"watcher:{i}" for i in range(5)]

    @pytest.mark.asyncio
    async def test_downtime_is_caught_up_once_not_replayed(self, table):
        # Due three days ago with an hourly interval: 72 slots were missed.
        row = table.add("watcher:1", HOURLY, NOW - timedelta(days=3))
        dispatched: list = []

        async def dispatch(claimed):
            dispatched.append(claimed["target"])

        assert await runner.tick(owner="a", now=NOW, dispatch=dispatch) == 1
        assert table.rows[row["id"]]["next_run_at"] == NOW + timedelta(hours=1)
        for minutes in (1, 10, 59):
            later = NOW + timedelta(minutes=minutes)
            assert await runner.tick(owner="a", now=later, dispatch=dispatch) == 0
        assert dispatched == ["watcher:1"]

    @pytest.mark.asyncio
    async def test_missed_daily_briefing_runs_once_then_returns_to_its_time(
        self, table
    ):
        spec = {"kind": "daily", "time": "07:00"}
        row = table.add(
            "briefing:1",
            spec,
            NOW - timedelta(days=4),
            kind="briefing",
            tz="America/New_York",
        )

        async def dispatch(_row):
            return None

        assert await runner.tick(owner="a", now=NOW, dispatch=dispatch) == 1
        # NOW is 08:00 in New York (EDT), so the next 07:00 is tomorrow.
        assert table.rows[row["id"]]["next_run_at"] == datetime(
            2026, 6, 2, 11, 0, tzinfo=UTC
        )

    @pytest.mark.asyncio
    async def test_a_failed_dispatch_is_recorded_and_does_not_stop_the_pass(
        self, table
    ):
        first = table.add("watcher:1", HOURLY, NOW - timedelta(minutes=2))
        table.add("watcher:2", HOURLY, NOW - timedelta(minutes=1))
        dispatched: list = []

        async def dispatch(row):
            if row["target"] == "watcher:1":
                raise RuntimeError("queue unavailable")
            dispatched.append(row["target"])

        assert await runner.tick(owner="a", now=NOW, dispatch=dispatch) == 2
        assert dispatched == ["watcher:2"]
        assert table.rows[first["id"]]["last_error"] == "queue unavailable"

    @pytest.mark.asyncio
    async def test_default_dispatch_submits_the_command_for_the_kind(self, monkeypatch):
        calls: list = []

        def fake_submit(app, name, args):
            calls.append((app, name, args))
            return "command:1"

        import surreal_commands

        monkeypatch.setattr(surreal_commands, "submit_command", fake_submit)
        await runner.submit_scheduled_command(
            {"kind": "watcher", "target": "watcher:9"}
        )
        await runner.submit_scheduled_command(
            {"kind": "briefing", "target": "briefing:2"}
        )
        assert calls == [
            (
                "open_notebook",
                "run_watcher",
                {"watcher_id": "watcher:9", "trigger": "schedule"},
            ),
            (
                "open_notebook",
                "run_briefing",
                {"briefing_id": "briefing:2", "trigger": "schedule"},
            ),
        ]
        with pytest.raises(ValueError):
            await runner.submit_scheduled_command({"kind": "other", "target": "x"})

    @pytest.mark.asyncio
    async def test_the_loop_survives_a_failing_tick_and_stops_on_request(
        self, monkeypatch
    ):
        stop = asyncio.Event()
        ticks: list = []

        async def flaky_tick(owner=None, now=None, dispatch=None):
            ticks.append(1)
            if len(ticks) == 1:
                raise RuntimeError("database unreachable")
            stop.set()
            return 0

        monkeypatch.setattr(runner, "tick", flaky_tick)
        await asyncio.wait_for(runner.run_forever(stop=stop, interval=0.01), timeout=2)
        assert len(ticks) == 2


class TestWhereItRuns:
    def test_mode_defaults_to_worker_and_ignores_junk(self, monkeypatch):
        monkeypatch.delenv("OPEN_NOTEBOOK_SCHEDULER", raising=False)
        assert runner.scheduler_mode() == "worker"
        monkeypatch.setenv("OPEN_NOTEBOOK_SCHEDULER", "API")
        assert runner.scheduler_mode() == "api"
        monkeypatch.setenv("OPEN_NOTEBOOK_SCHEDULER", "off")
        assert runner.scheduler_mode() == "off"
        monkeypatch.setenv("OPEN_NOTEBOOK_SCHEDULER", "everywhere")
        assert runner.scheduler_mode() == "worker"

    def test_interval_has_a_floor(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_SCHEDULER_INTERVAL", "0.1")
        assert runner.scheduler_interval() == 5
        monkeypatch.setenv("OPEN_NOTEBOOK_SCHEDULER_INTERVAL", "abc")
        assert runner.scheduler_interval() == 30

    def test_only_the_worker_process_starts_the_thread(self, monkeypatch):
        monkeypatch.delenv("OPEN_NOTEBOOK_SCHEDULER", raising=False)
        assert runner.is_worker_process("/venv/bin/surreal-commands-worker")
        assert not runner.is_worker_process("/venv/bin/uvicorn")
        assert not runner.is_worker_process("/venv/bin/pytest")
        # Importing the commands package in the API or in tests starts nothing.
        assert runner.start_in_worker_process() is False

    def test_worker_start_is_skipped_when_mode_is_not_worker(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_SCHEDULER", "off")
        monkeypatch.setattr(runner, "is_worker_process", lambda argv0=None: True)
        assert runner.start_in_worker_process() is False

    @pytest.mark.asyncio
    async def test_api_task_only_starts_in_api_mode(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_SCHEDULER", "worker")
        assert runner.start_api_task() is None
        monkeypatch.setenv("OPEN_NOTEBOOK_SCHEDULER", "api")

        async def idle(*args, **kwargs):
            await asyncio.sleep(3600)

        monkeypatch.setattr(runner, "run_forever", idle)
        task = runner.start_api_task()
        assert task is not None
        task.cancel()
