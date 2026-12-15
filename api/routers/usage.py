"""Usage of AI models: totals and the event log (ADR-020).

Everything served here was recorded locally in the ``usage_event`` table.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from loguru import logger
from pydantic import BaseModel

from api.principal import Principal, get_principal
from api.routers._usage_shared import MAX_PAGE_SIZE, resolve_range
from open_notebook.exceptions import OpenNotebookError, PermissionDeniedError
from open_notebook.observability import store

router = APIRouter()


class UsageTotals(BaseModel):
    calls: int
    input_tokens: int
    output_tokens: int
    errors: int
    estimated_calls: int
    avg_latency_ms: float


class UsageByDay(UsageTotals):
    day: str


class UsageByModel(UsageTotals):
    provider: str
    model: str
    kind: str


class UsageByFeature(UsageTotals):
    feature: str


class UsageSummaryResponse(BaseModel):
    start: str
    end: str
    totals: UsageTotals
    by_day: List[UsageByDay]
    by_model: List[UsageByModel]
    by_feature: List[UsageByFeature]


class UsageEvent(BaseModel):
    id: Optional[str] = None
    created: Optional[str] = None
    kind: str
    feature: str
    provider: str
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    tokens_estimated: bool = False
    latency_ms: float = 0
    success: bool = True
    blocked: bool = False
    error_class: Optional[str] = None
    dest_host: str
    dest_is_local: bool
    egress: bool = True
    chars_sent: int = 0
    bytes_sent: int = 0
    content_hash: Optional[str] = None
    notebook_id: Optional[str] = None
    source_id: Optional[str] = None
    note_id: Optional[str] = None


class UsageEventsResponse(BaseModel):
    events: List[UsageEvent]
    total: int
    limit: int
    offset: int


def _own_calls(principal: Principal) -> Optional[str]:
    """Admins see every call; anyone else only the calls their requests made."""
    if principal.is_admin:
        return None
    if not principal.user_id:
        raise PermissionDeniedError("Only an admin can see usage.")
    return principal.user_id


@router.get("/usage/summary", response_model=UsageSummaryResponse)
async def get_usage_summary(
    start: Optional[str] = Query(None, description="ISO date or date-time (UTC)"),
    end: Optional[str] = Query(None, description="ISO date (inclusive) or date-time"),
    principal: Principal = Depends(get_principal),
) -> Dict[str, Any]:
    """Model-call totals grouped by day, provider/model and feature.

    Defaults to the last 30 days. Days are UTC calendar days.
    """
    try:
        start_at, end_at = resolve_range(start, end)
        return await store.usage_summary(
            start_at, end_at, user_id=_own_calls(principal)
        )
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error building usage summary: {e}")
        raise HTTPException(status_code=500, detail="Error building usage summary")


@router.get("/usage/events", response_model=UsageEventsResponse)
async def list_usage_events(
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    kind: Optional[str] = Query(
        None, description="llm, embedding, tts, stt, image or reranker"
    ),
    provider: Optional[str] = Query(None),
    feature: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(get_principal),
) -> Dict[str, Any]:
    """Recorded model calls, newest first (only the caller's own, unless admin)."""
    try:
        start_at, end_at = resolve_range(start, end)
        return await store.list_events(
            limit=limit,
            offset=offset,
            start=start_at,
            end=end_at,
            kinds=[kind] if kind else list(store.MODEL_KINDS),
            provider=provider,
            feature=feature,
            user_id=_own_calls(principal),
        )
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error listing usage events: {e}")
        raise HTTPException(status_code=500, detail="Error listing usage events")
