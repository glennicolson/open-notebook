"""Query-parameter helpers shared by the usage and privacy routers."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Optional, Tuple

from open_notebook.exceptions import InvalidInputError

DEFAULT_RANGE_DAYS = 30
MAX_PAGE_SIZE = 200


def _parse(value: str, name: str) -> Tuple[datetime, bool]:
    """Parse an ISO date or datetime. Returns (UTC datetime, was a bare date)."""
    text = value.strip()
    try:
        if len(text) == 10:
            day = date.fromisoformat(text)
            return datetime.combine(day, time.min, tzinfo=timezone.utc), True
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as e:
        raise InvalidInputError(
            f"Invalid '{name}': use an ISO date (2026-01-31) or date-time."
        ) from e
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc), False


def resolve_range(
    start: Optional[str],
    end: Optional[str],
    default_days: int = DEFAULT_RANGE_DAYS,
) -> Tuple[datetime, datetime]:
    """Turn optional ``start`` / ``end`` parameters into a half-open UTC range.

    A bare end date is inclusive (the range runs to the end of that day).
    Without ``start`` the range covers the ``default_days`` before ``end``.
    """
    now = datetime.now(timezone.utc)
    if end:
        end_at, bare = _parse(end, "end")
        if bare:
            end_at += timedelta(days=1)
    else:
        end_at = now + timedelta(seconds=1)
    if start:
        start_at, _ = _parse(start, "start")
    else:
        start_at = end_at - timedelta(days=default_days)
    if start_at >= end_at:
        raise InvalidInputError("'start' must be before 'end'.")
    return start_at, end_at
