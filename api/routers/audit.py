"""
The audit log, for admins (ADR-030; api/audit.py).

- GET /audit               newest first; filter by event, actor, outcome, dates
- GET /audit/export.csv    the same filters, as CSV (up to 10,000 rows)
- GET /audit/settings, PUT /audit/settings    retention in days (default 365)
"""

import csv
import io
import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response

from api import audit
from api.models_accounts import (
    AuditEventEntry,
    AuditEventListResponse,
    AuditSettingsRequest,
    AuditSettingsResponse,
)
from api.principal import Principal, require_admin, require_interactive_admin

router = APIRouter(prefix="/audit", tags=["audit"])

CSV_COLUMNS = [
    "at",
    "event",
    "outcome",
    "actor",
    "actor_name",
    "via",
    "target",
    "client",
    "detail",
]


@router.get("", response_model=AuditEventListResponse)
async def list_audit_events(
    event: Optional[str] = Query(None, max_length=60),
    actor: Optional[str] = Query(None, max_length=200),
    outcome: Optional[str] = Query(None, pattern="^(success|failure)$"),
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(require_admin),
):
    rows = await audit.list_events(
        event=event,
        actor=actor,
        outcome=outcome,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return AuditEventListResponse(
        events=[AuditEventEntry(**row) for row in rows],
        event_types=list(audit.EVENTS),
    )


def _csv_cell(value: object) -> str:
    text = (
        json.dumps(value, default=str)
        if isinstance(value, dict)
        else ("" if value is None else str(value))
    )
    # Keep spreadsheet programs from running a cell as a formula.
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    return text


@router.get("/export.csv")
async def export_audit_events(
    event: Optional[str] = Query(None, max_length=60),
    actor: Optional[str] = Query(None, max_length=200),
    outcome: Optional[str] = Query(None, pattern="^(success|failure)$"),
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    principal: Principal = Depends(require_admin),
):
    rows = await audit.list_events(
        event=event,
        actor=actor,
        outcome=outcome,
        since=since,
        until=until,
        limit=10_000,
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        at = row.get("at")
        writer.writerow(
            [at.isoformat() if isinstance(at, datetime) else ""]
            + [_csv_cell(row.get(column)) for column in CSV_COLUMNS[1:]]
        )
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="audit-log.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/settings", response_model=AuditSettingsResponse)
async def get_audit_settings(principal: Principal = Depends(require_admin)):
    return AuditSettingsResponse(retention_days=await audit.get_retention_days())


@router.put("/settings", response_model=AuditSettingsResponse)
async def update_audit_settings(
    payload: AuditSettingsRequest,
    request: Request,
    principal: Principal = Depends(require_interactive_admin),
):
    before = await audit.get_retention_days()
    days = await audit.set_retention_days(payload.retention_days)
    await audit.record(
        "audit.retention_changed",
        request=request,
        principal=principal,
        detail={"from": before, "to": days},
    )
    return AuditSettingsResponse(retention_days=days)
