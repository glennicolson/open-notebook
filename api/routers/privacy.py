"""Privacy: the local-only switch and the egress ledger (ADR-020)."""

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from loguru import logger
from pydantic import BaseModel, Field

from api import audit
from api.principal import Principal, require_admin, require_interactive_admin
from api.routers._usage_shared import MAX_PAGE_SIZE, resolve_range
from api.routers.usage import UsageEvent
from open_notebook.exceptions import OpenNotebookError
from open_notebook.observability import settings as privacy_settings
from open_notebook.observability import store

router = APIRouter()


class PrivacyStatusResponse(BaseModel):
    local_only: bool = Field(..., description="Whether local-only mode is in effect")
    local_only_locked: bool = Field(
        ..., description="True when the environment forces local-only mode on"
    )
    local_only_env_var: str
    recording_enabled: bool
    recording_locked: bool = Field(
        ..., description="True when the environment turns usage recording off"
    )
    recording_env_var: str
    retention_days: int
    allowed_hosts: List[str]
    allowed_hosts_env_var: str


class PrivacySettingsUpdate(BaseModel):
    local_only_mode: Optional[bool] = None
    recording_enabled: Optional[bool] = None
    retention_days: Optional[int] = None


class EgressHost(BaseModel):
    host: str
    is_local: bool
    providers: List[str]
    requests: int
    bytes_sent: int
    last_seen: Optional[str] = None


class PrivacySummaryResponse(BaseModel):
    start: str
    end: str
    requests: int
    bytes_sent: int
    local_requests: int
    local_bytes_sent: int
    external_requests: int
    external_bytes_sent: int
    blocked_requests: int
    hosts: List[EgressHost]


class PrivacyLedgerResponse(BaseModel):
    events: List[UsageEvent]
    total: int
    limit: int
    offset: int


@router.get("/privacy/status", response_model=PrivacyStatusResponse)
async def get_privacy_status() -> Dict[str, Any]:
    """Local-only mode and recording state, including environment overrides."""
    try:
        return await privacy_settings.get_privacy_status()
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error fetching privacy status: {e}")
        raise HTTPException(status_code=500, detail="Error fetching privacy status")


@router.put("/privacy/settings", response_model=PrivacyStatusResponse)
async def update_privacy_settings(
    update: PrivacySettingsUpdate,
    request: Request,
    principal: Principal = Depends(require_interactive_admin),
) -> Dict[str, Any]:
    """Change local-only mode, usage recording or retention (admins only).

    Returns 422 when the environment overrides the setting being changed.
    """
    try:
        result = await privacy_settings.update_privacy_settings(
            local_only_mode=update.local_only_mode,
            recording_enabled=update.recording_enabled,
            retention_days=update.retention_days,
        )
        changed = {
            key: value
            for key, value in {
                "local_only_mode": update.local_only_mode,
                "recording_enabled": update.recording_enabled,
                "retention_days": update.retention_days,
            }.items()
            if value is not None
        }
        await audit.record(
            "privacy.changed",
            request=request,
            principal=principal,
            target="privacy",
            detail=changed,
        )
        return result
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error updating privacy settings: {e}")
        raise HTTPException(status_code=500, detail="Error updating privacy settings")


@router.get(
    "/privacy/summary",
    response_model=PrivacySummaryResponse,
    dependencies=[Depends(require_admin)],
)
async def get_privacy_summary(
    days: int = Query(30, ge=1, le=3650, description="Look-back window in days"),
) -> Dict[str, Any]:
    """How many requests and bytes went to each destination host."""
    try:
        start_at, end_at = resolve_range(None, None, default_days=days)
        return await store.egress_summary(start_at, end_at)
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error building privacy summary: {e}")
        raise HTTPException(status_code=500, detail="Error building privacy summary")


@router.get(
    "/privacy/ledger",
    response_model=PrivacyLedgerResponse,
    dependencies=[Depends(require_admin)],
)
async def list_privacy_ledger(
    destination: Literal["all", "local", "external"] = Query("all"),
    provider: Optional[str] = Query(None),
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
) -> Dict[str, Any]:
    """The ledger: every outbound request that carried user content, and
    every request local-only mode refused. Newest first."""
    try:
        start_at, end_at = resolve_range(start, end)
        return await store.list_events(
            limit=limit,
            offset=offset,
            start=start_at,
            end=end_at,
            provider=provider,
            is_local={"local": True, "external": False}.get(destination),
            egress_only=True,
        )
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error listing the privacy ledger: {e}")
        raise HTTPException(status_code=500, detail="Error listing the privacy ledger")
