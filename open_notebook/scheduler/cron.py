"""Five-field cron expressions (minute hour day-of-month month day-of-week).

Supports ``*``, numbers, ranges (``1-5``), lists (``1,15``), steps (``*/15``,
``0-30/10``) and the names ``jan``-``dec`` / ``sun``-``sat``. Day of week is
0-6 with 0 = Sunday (7 is accepted as Sunday too). As in classic cron, when
both day-of-month and day-of-week are restricted a day matching either runs.

Times are wall-clock times in the schedule's timezone; the caller converts.
No dependency: the matcher walks days, then hours, then minutes, so finding
the next run takes at most a few thousand comparisons.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import FrozenSet, List, Tuple

_MONTHS = {
    name: index
    for index, name in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}  # fmt: skip
_DAYS = {
    name: index
    for index, name in enumerate(["sun", "mon", "tue", "wed", "thu", "fri", "sat"])
}
_FIELDS: List[Tuple[str, int, int, dict]] = [
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _DAYS),
]
MAX_LOOKAHEAD_DAYS = 366 * 5


@dataclass(frozen=True)
class CronSpec:
    minutes: FrozenSet[int]
    hours: FrozenSet[int]
    days: FrozenSet[int]
    months: FrozenSet[int]
    weekdays: FrozenSet[int]  # 0 = Sunday
    days_restricted: bool
    weekdays_restricted: bool

    def day_matches(self, moment: datetime) -> bool:
        if moment.month not in self.months:
            return False
        weekday = (moment.weekday() + 1) % 7  # Python: Monday = 0
        day_ok = moment.day in self.days
        weekday_ok = weekday in self.weekdays
        if self.days_restricted and self.weekdays_restricted:
            return day_ok or weekday_ok
        return day_ok and weekday_ok


def _value(token: str, low: int, high: int, names: dict, field: str) -> int:
    token = token.strip().lower()
    if token in names:
        return names[token]
    try:
        value = int(token)
    except ValueError as e:
        raise ValueError(f"Invalid {field} value '{token}' in cron expression") from e
    if not low <= value <= high:
        raise ValueError(f"{field.capitalize()} value {value} is out of range")
    return value


def _field(text: str, low: int, high: int, names: dict, field: str) -> FrozenSet[int]:
    values: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"Empty {field} in cron expression")
        step = 1
        if "/" in part:
            part, step_text = part.split("/", 1)
            try:
                step = int(step_text)
            except ValueError as e:
                raise ValueError(
                    f"Invalid step '{step_text}' in cron expression"
                ) from e
            if step < 1:
                raise ValueError("A cron step must be at least 1")
        if part == "*":
            start, end = low, high
        elif "-" in part:
            first, last = part.split("-", 1)
            start = _value(first, low, high, names, field)
            end = _value(last, low, high, names, field)
            if start > end:
                raise ValueError(f"Invalid {field} range '{part}'")
        else:
            start = _value(part, low, high, names, field)
            end = high if step > 1 else start
        values.update(range(start, end + 1, step))
    return frozenset(values)


def parse_cron(expression: str) -> CronSpec:
    parts = str(expression or "").split()
    if len(parts) != 5:
        raise ValueError(
            "A cron expression has five fields: minute hour day-of-month month "
            "day-of-week (for example '0 7 * * 1-5')"
        )
    parsed = [
        _field(text, low, high, names, field)
        for text, (field, low, high, names) in zip(parts, _FIELDS)
    ]
    weekdays = frozenset(0 if day == 7 else day for day in parsed[4])
    return CronSpec(
        minutes=parsed[0],
        hours=parsed[1],
        days=parsed[2],
        months=parsed[3],
        weekdays=weekdays,
        days_restricted=parts[2] != "*",
        weekdays_restricted=parts[4] != "*",
    )


def next_cron_time(spec: CronSpec, after: datetime) -> datetime:
    """First naive wall-clock minute strictly after ``after`` that matches."""
    start = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    day = start.replace(hour=0, minute=0)
    for offset in range(MAX_LOOKAHEAD_DAYS):
        candidate_day = day + timedelta(days=offset)
        if not spec.day_matches(candidate_day):
            continue
        for hour in sorted(spec.hours):
            for minute in sorted(spec.minutes):
                moment = candidate_day.replace(hour=hour, minute=minute)
                if moment >= start:
                    return moment
    raise ValueError("The cron expression never matches")
