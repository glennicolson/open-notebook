"""Schedule specs and next-run arithmetic. Pure functions, no I/O.

A spec is a small dict stored on the ``schedule`` row:

- ``{"kind": "interval", "minutes": 60}``: every N minutes
- ``{"kind": "daily", "time": "07:30"}``: every day at a local time
- ``{"kind": "weekly", "weekday": 0, "time": "07:30"}``: weekly, 0 = Monday
- ``{"kind": "cron", "expr": "0 7 * * 1-5"}``: a five-field cron expression
  (``open_notebook.scheduler.cron``), at most once every 5 minutes

``daily`` and ``weekly`` times are wall-clock times in the schedule's
timezone (an IANA name), so a 07:30 briefing stays at 07:30 across daylight
saving changes.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MIN_INTERVAL_MINUTES = 5
MAX_INTERVAL_MINUTES = 60 * 24 * 30
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def parse_time_of_day(value: str) -> tuple[int, int]:
    match = _TIME_RE.match(str(value or "").strip())
    if not match:
        raise ValueError(f"Invalid time of day '{value}': expected HH:MM (24-hour)")
    return int(match.group(1)), int(match.group(2))


def resolve_timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(str(name or "UTC"))
    except (ZoneInfoNotFoundError, ValueError, OSError) as e:
        raise ValueError(f"Unknown timezone '{name}'") from e


def validate_spec(spec: Dict[str, Any], tz_name: str = "UTC") -> Dict[str, Any]:
    """Return a normalized copy of a spec, or raise ValueError."""
    resolve_timezone(tz_name)
    kind = spec.get("kind")
    if kind == "interval":
        try:
            minutes = int(spec.get("minutes", 0))
        except (TypeError, ValueError) as e:
            raise ValueError("Interval must be a whole number of minutes") from e
        if not MIN_INTERVAL_MINUTES <= minutes <= MAX_INTERVAL_MINUTES:
            raise ValueError(
                f"Interval must be between {MIN_INTERVAL_MINUTES} and "
                f"{MAX_INTERVAL_MINUTES} minutes"
            )
        return {"kind": "interval", "minutes": minutes}
    if kind == "daily":
        hour, minute = parse_time_of_day(spec.get("time", ""))
        return {"kind": "daily", "time": f"{hour:02d}:{minute:02d}"}
    if kind == "weekly":
        hour, minute = parse_time_of_day(spec.get("time", ""))
        try:
            weekday = int(spec.get("weekday", -1))
        except (TypeError, ValueError) as e:
            raise ValueError("Weekday must be 0 (Monday) to 6 (Sunday)") from e
        if not 0 <= weekday <= 6:
            raise ValueError("Weekday must be 0 (Monday) to 6 (Sunday)")
        return {
            "kind": "weekly",
            "weekday": weekday,
            "time": f"{hour:02d}:{minute:02d}",
        }
    if kind == "cron":
        from open_notebook.scheduler.cron import parse_cron

        expr = " ".join(str(spec.get("expr") or "").split())
        parsed = parse_cron(expr)
        marks = sorted(parsed.minutes)
        if len(marks) > 1:
            gaps = [b - a for a, b in zip(marks, marks[1:])]
            gaps.append(60 - marks[-1] + marks[0])
            if min(gaps) < MIN_INTERVAL_MINUTES:
                raise ValueError(
                    f"A cron schedule may run at most every {MIN_INTERVAL_MINUTES} minutes"
                )
        return {"kind": "cron", "expr": expr}
    raise ValueError(f"Unknown schedule kind '{kind}'")


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def next_run_after(spec: Dict[str, Any], tz_name: str, after: datetime) -> datetime:
    """First run time strictly after ``after``, as an aware UTC datetime.

    Always computed from ``after`` (normally "now"), never from the previous
    run time. After downtime that is what makes a schedule run once and then
    resume its rhythm instead of replaying every slot it missed.
    """
    spec = validate_spec(spec, tz_name)
    after_utc = _as_utc(after)
    if spec["kind"] == "interval":
        return after_utc + timedelta(minutes=spec["minutes"])

    zone = resolve_timezone(tz_name)
    if spec["kind"] == "cron":
        from open_notebook.scheduler.cron import next_cron_time, parse_cron

        parsed = parse_cron(spec["expr"])
        local = after_utc.astimezone(zone).replace(tzinfo=None)
        for _ in range(4):
            naive = next_cron_time(parsed, local)
            candidate = naive.replace(tzinfo=zone).astimezone(timezone.utc)
            if candidate > after_utc:
                return candidate
            local = naive
        raise ValueError("Could not compute the next run time")  # pragma: no cover
    hour, minute = parse_time_of_day(spec["time"])
    local_after = after_utc.astimezone(zone)
    for offset in range(0, 9):
        day = (local_after + timedelta(days=offset)).date()
        if spec["kind"] == "weekly" and day.weekday() != spec["weekday"]:
            continue
        # Build the wall-clock time on that date, then let the zone decide the
        # UTC instant (so the offset is right on either side of a DST change).
        candidate = datetime(
            day.year, day.month, day.day, hour, minute, tzinfo=zone
        ).astimezone(timezone.utc)
        if candidate > after_utc:
            return candidate
    raise ValueError("Could not compute the next run time")  # pragma: no cover
