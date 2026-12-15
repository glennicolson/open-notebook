"""
How shared things are used: per notebook for its owner, instance-wide for
admins (open_notebook/collab/analytics.py).

Only counts are kept for links, widgets and gallery entries: nobody's
address, browser or identity. Visits record the signed-in user's name, and
are shown only to the notebook's owner (and admins).
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api.permissions import NB_OWNER, Principal, caller, notebook_access, require_admin
from api.principal import KIND_USER
from open_notebook.collab import analytics

router = APIRouter(tags=["usage-analytics"])


async def record_notebook_visit(
    principal: Principal, notebook_id: str, owner: Optional[str]
) -> None:
    """Note that a signed-in person opened a notebook someone else owns.

    Only people signed in to the app count (not access keys, share links or
    the configured admin login), and never the owner. Never raises.
    """
    who = caller(principal)
    if who.kind != KIND_USER or not who.user_id:
        return
    if owner and str(owner) == who.user_id:
        return
    await analytics.record_visit(
        str(notebook_id), who.user_id, who.display_name or who.username or ""
    )


class DayCount(BaseModel):
    day: str
    count: int


class SharedItemUsage(BaseModel):
    kind: str
    target: str
    label: str = ""
    detail: str = ""
    total: int
    by_day: List[DayCount]


class NotebookVisitor(BaseModel):
    user_id: str
    user_name: str
    visits: int
    first_at: Optional[str] = None
    last_at: Optional[str] = None


class NotebookUsageResponse(BaseModel):
    days: int
    items: List[SharedItemUsage]
    views_by_day: List[DayCount]
    total_views: int
    visitors: List[NotebookVisitor]
    comments_by_day: List[DayCount]
    total_comments: int
    threads: int
    commenters: int


class ActivityTotals(BaseModel):
    views: int
    share_link_views: int
    widget_views: int
    gallery_views: int
    comments: int
    new_notebooks: int
    active_users: int
    visitors: int


class TopNotebook(BaseModel):
    notebook_id: str
    name: str
    views: int
    comments: int
    visitors: int


class InstanceActivityResponse(BaseModel):
    days: int
    views_by_day: List[DayCount]
    comments_by_day: List[DayCount]
    new_notebooks_by_day: List[DayCount]
    active_users_by_day: List[DayCount]
    totals: ActivityTotals
    top_notebooks: List[TopNotebook]


@router.get(
    "/notebooks/{notebook_id}/usage-analytics", response_model=NotebookUsageResponse
)
async def notebook_usage_analytics(
    notebook_id: str,
    days: int = Query(30, ge=1, le=analytics.MAX_DAYS),
    principal: Principal = notebook_access(NB_OWNER),
):
    """Views of the notebook's links, widgets and gallery entry, who opened
    it and its comment activity. The notebook's owner only."""
    return await analytics.notebook_usage(notebook_id, days)


@router.get(
    "/admin/activity",
    response_model=InstanceActivityResponse,
    dependencies=[Depends(require_admin)],
)
async def instance_activity(days: int = Query(30, ge=1, le=analytics.MAX_DAYS)):
    """Activity across the instance, by day, and the busiest notebooks."""
    return await analytics.instance_activity(days)
