"""The ``schedule`` table: upsert, claim, delete.

Claiming is the part that matters. Two processes may run the loop at the same
time (two workers, or the worker and the API during a config change), and both
will see the same due row. Each computes the next run time and issues

    UPDATE <row> SET claim_seq += 1, next_run_at = <next>, ...
        WHERE claim_seq = <the value it read> AND enabled = true

SurrealDB runs the statement in one transaction, so exactly one of them
matches; the other gets no row back (or a retriable transaction conflict) and
skips the tick.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from loguru import logger

from open_notebook.access import acting_user_id
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.scheduler.spec import next_run_after, validate_spec


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def upsert_schedule(
    kind: str,
    target: str,
    spec: Dict[str, Any],
    tz_name: str = "UTC",
    enabled: bool = True,
    now: Optional[datetime] = None,
    run_immediately: bool = False,
) -> Dict[str, Any]:
    """Create or replace the schedule of a target (one schedule per target).

    The next run is recomputed from ``now``. ``run_immediately`` makes a new
    interval schedule due at once (a watcher's first sync shouldn't wait a
    full interval).
    """
    now = now or utcnow()
    spec = validate_spec(spec, tz_name)
    next_run = now if run_immediately else next_run_after(spec, tz_name, now)
    values = {
        "kind": kind,
        "target": str(target),
        "spec": spec,
        "timezone": tz_name,
        "enabled": enabled,
        "next_run_at": next_run,
        "now": now,
        # The job runs as the person who scheduled it (ADR-045); a schedule
        # from before accounts is adopted by the next person to change it.
        "created_by": acting_user_id(),
    }
    rows = await repo_query(
        "UPDATE schedule SET kind = $kind, spec = $spec, timezone = $timezone, "
        "enabled = $enabled, next_run_at = $next_run_at, claim_seq += 1, "
        "created_by = created_by OR $created_by, "
        "updated = $now WHERE target = $target RETURN AFTER",
        values,
    )
    if not rows:
        rows = await repo_query(
            "CREATE schedule SET kind = $kind, target = $target, spec = $spec, "
            "timezone = $timezone, enabled = $enabled, next_run_at = $next_run_at, "
            "claim_seq = 0, created_by = $created_by, created = $now, updated = $now",
            values,
        )
    return rows[0]


async def get_schedule_for(target: str) -> Optional[Dict[str, Any]]:
    rows = await repo_query(
        "SELECT * FROM schedule WHERE target = $target LIMIT 1",
        {"target": str(target)},
    )
    return rows[0] if rows else None


async def set_schedule_enabled(
    target: str, enabled: bool, now: Optional[datetime] = None
) -> None:
    """Pause or resume. Resuming recomputes the next run from now."""
    now = now or utcnow()
    schedule = await get_schedule_for(target)
    if not schedule:
        return
    next_run = schedule.get("next_run_at")
    if enabled:
        next_run = next_run_after(
            schedule["spec"], schedule.get("timezone") or "UTC", now
        )
    await repo_query(
        "UPDATE schedule SET enabled = $enabled, next_run_at = $next_run_at, "
        "claim_seq += 1, updated = $now WHERE target = $target",
        {
            "enabled": enabled,
            "next_run_at": next_run,
            "now": now,
            "target": str(target),
        },
    )


async def delete_schedule_for(target: str) -> None:
    await repo_query("DELETE schedule WHERE target = $target", {"target": str(target)})


async def list_due(now: Optional[datetime] = None, limit: int = 50) -> List[dict]:
    return await repo_query(
        "SELECT * FROM schedule WHERE enabled = true AND next_run_at != NONE "
        "AND next_run_at <= $now ORDER BY next_run_at ASC LIMIT $limit",
        {"now": now or utcnow(), "limit": limit},
    )


async def claim(
    schedule: Dict[str, Any], owner: str, now: Optional[datetime] = None
) -> Optional[Dict[str, Any]]:
    """Try to claim one due schedule. Returns the claimed row, or None.

    The row's next run moves forward in the same statement, so a claimed tick
    can't be picked up again, and it moves to a time computed from ``now``, so
    slots missed during downtime collapse into this single run.
    """
    now = now or utcnow()
    try:
        next_run = next_run_after(
            schedule["spec"], schedule.get("timezone") or "UTC", now
        )
    except ValueError as e:
        # A spec that can't be scheduled would be "due" forever: park it.
        logger.error(f"Schedule {schedule.get('id')} has an invalid spec: {e}")
        await repo_query(
            "UPDATE $id SET enabled = false, last_error = $error, updated = $now",
            {
                "id": ensure_record_id(str(schedule["id"])),
                "error": str(e),
                "now": now,
            },
        )
        return None
    try:
        rows = await repo_query(
            "UPDATE $id SET claim_seq += 1, claimed_by = $owner, "
            "last_run_at = $now, next_run_at = $next_run_at, last_error = NONE, "
            "updated = $now WHERE claim_seq = $seq AND enabled = true RETURN AFTER",
            {
                "id": ensure_record_id(str(schedule["id"])),
                "owner": owner,
                "now": now,
                "next_run_at": next_run,
                "seq": int(schedule.get("claim_seq") or 0),
            },
        )
    except RuntimeError as e:
        # Transaction conflict: another process is claiming the same row.
        logger.debug(f"Lost the claim on schedule {schedule.get('id')}: {e}")
        return None
    return rows[0] if rows else None


async def record_schedule_error(schedule_id: str, error: str) -> None:
    try:
        await repo_query(
            "UPDATE $id SET last_error = $error, updated = $now",
            {
                "id": ensure_record_id(str(schedule_id)),
                "error": error[:500],
                "now": utcnow(),
            },
        )
    except Exception as e:  # pragma: no cover - best effort
        logger.debug(f"Could not record schedule error: {e}")
