"""Cron expressions for scheduled research (on top of the ADR-023 scheduler)."""

from datetime import datetime, timezone

import pytest

from open_notebook.scheduler.cron import next_cron_time, parse_cron
from open_notebook.scheduler.runner import SCHEDULED_COMMANDS
from open_notebook.scheduler.spec import next_run_after, validate_spec


def test_parse_fields_names_ranges_steps():
    spec = parse_cron("*/15 9-17 * jan,jul mon-fri")
    assert spec.minutes == {0, 15, 30, 45}
    assert spec.hours == set(range(9, 18))
    assert spec.months == {1, 7}
    assert spec.weekdays == {1, 2, 3, 4, 5}
    assert parse_cron("0 0 * * 7").weekdays == {0}  # 7 is Sunday too
    assert parse_cron("0-30/10 * * * *").minutes == {0, 10, 20, 30}


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "* * * *",
        "60 * * * *",
        "* 24 * * *",
        "* * 0 * *",
        "* * * 13 *",
        "a * * * *",
        "*/0 * * * *",
        "5-1 * * * *",
    ],
)
def test_invalid_expressions(bad):
    with pytest.raises(ValueError):
        parse_cron(bad)


def test_next_time_simple_and_rollover():
    after = datetime(2026, 3, 2, 8, 59)  # a Monday
    assert next_cron_time(parse_cron("0 9 * * mon-fri"), after) == datetime(
        2026, 3, 2, 9, 0
    )
    friday_evening = datetime(2026, 3, 6, 18, 0)
    assert next_cron_time(parse_cron("0 9 * * mon-fri"), friday_evening) == datetime(
        2026, 3, 9, 9, 0
    )
    assert next_cron_time(parse_cron("30 6 1 * *"), datetime(2026, 1, 31, 7)) == (
        datetime(2026, 2, 1, 6, 30)
    )
    # Strictly after: a time that matches exactly moves on.
    assert next_cron_time(parse_cron("0 9 * * *"), datetime(2026, 3, 2, 9, 0)) == (
        datetime(2026, 3, 3, 9, 0)
    )


def test_day_of_month_or_day_of_week():
    # Classic cron: both restricted means either matches.
    spec = parse_cron("0 12 13 * fri")
    after = datetime(2026, 3, 1)
    first = next_cron_time(spec, after)
    assert first == datetime(2026, 3, 6, 12, 0)  # the first Friday
    assert next_cron_time(spec, datetime(2026, 3, 12, 13)) == datetime(2026, 3, 13, 12)


def test_leap_day():
    assert next_cron_time(parse_cron("0 0 29 2 *"), datetime(2026, 1, 1)) == datetime(
        2028, 2, 29, 0, 0
    )


def test_spec_validation_and_min_gap():
    assert validate_spec({"kind": "cron", "expr": "  0   7 * *  1 "}) == {
        "kind": "cron",
        "expr": "0 7 * * 1",
    }
    with pytest.raises(ValueError):
        validate_spec({"kind": "cron", "expr": "* * * * *"})
    with pytest.raises(ValueError):
        validate_spec({"kind": "cron", "expr": "0,2 * * * *"})
    assert validate_spec({"kind": "cron", "expr": "*/5 * * * *"})["kind"] == "cron"


def test_next_run_uses_the_schedule_timezone():
    after = datetime(2026, 7, 1, 0, 0, tzinfo=timezone.utc)
    # 07:00 in Berlin in summer is 05:00 UTC.
    run = next_run_after({"kind": "cron", "expr": "0 7 * * *"}, "Europe/Berlin", after)
    assert run == datetime(2026, 7, 1, 5, 0, tzinfo=timezone.utc)


def test_research_is_a_scheduled_kind():
    assert SCHEDULED_COMMANDS["research"] == ("run_scheduled_research", "schedule_id")
