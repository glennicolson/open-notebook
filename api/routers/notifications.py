"""
The signed-in person's notifications: mentions in comments and replies in
threads they took part in (api/routers/comments.py).

- GET  /notifications               newest first (``unread_only``, ``limit``)
- GET  /notifications/unread-count  for the bell
- POST /notifications/{id}/read     mark one read
- POST /notifications/read-all      mark all read

Each person sees only their own. A notification about a notebook they can
no longer open is not shown. Without accounts there is nobody to notify.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api.permissions import Principal, get_principal, notebook_roles
from open_notebook.collab import comments as store
from open_notebook.exceptions import NotFoundError

router = APIRouter(tags=["notifications"])


class NotificationResponse(BaseModel):
    id: str
    kind: str
    comment_id: Optional[str] = None
    thread_id: Optional[str] = None
    notebook_id: Optional[str] = None
    notebook_name: str = ""
    target_kind: Optional[str] = None
    target_id: Optional[str] = None
    actor_name: str = ""
    excerpt: str = ""
    read: bool = False
    created: Optional[str] = None


class NotificationListResponse(BaseModel):
    notifications: List[NotificationResponse]
    unread: int


class UnreadCountResponse(BaseModel):
    unread: int


class NotificationsMarkedResponse(BaseModel):
    ok: bool = True


async def _readable(principal: Principal, notebook_ids: List[str]) -> set:
    wanted = [n for n in dict.fromkeys(notebook_ids) if n]
    if not wanted:
        return set()
    roles = await notebook_roles(principal, wanted)
    return {n for n, role in roles.items() if role}


async def _unread(principal: Principal) -> int:
    if not principal.user_id:
        return 0
    rows = await store.unread_notebooks(principal.user_id)
    readable = await _readable(
        principal, [str(r["notebook"]) for r in rows if r.get("notebook")]
    )
    return sum(1 for r in rows if str(r.get("notebook")) in readable)


@router.get("/notifications", response_model=NotificationListResponse)
async def list_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(30, ge=1, le=200),
    principal: Principal = Depends(get_principal),
):
    if not principal.user_id:
        return NotificationListResponse(notifications=[], unread=0)
    rows = await store.list_notifications(principal.user_id, limit, unread_only)
    readable = await _readable(principal, [r["notebook_id"] for r in rows])
    return NotificationListResponse(
        notifications=[
            NotificationResponse(**r) for r in rows if r["notebook_id"] in readable
        ],
        unread=await _unread(principal),
    )


@router.get("/notifications/unread-count", response_model=UnreadCountResponse)
async def unread_count(principal: Principal = Depends(get_principal)):
    return UnreadCountResponse(unread=await _unread(principal))


@router.post("/notifications/read-all", response_model=NotificationsMarkedResponse)
async def mark_all_read(principal: Principal = Depends(get_principal)):
    if principal.user_id:
        await store.mark_all_read(principal.user_id)
    return NotificationsMarkedResponse()


@router.post(
    "/notifications/{notification_id}/read",
    response_model=NotificationsMarkedResponse,
)
async def mark_read(
    notification_id: str, principal: Principal = Depends(get_principal)
):
    if not principal.user_id:
        return NotificationsMarkedResponse()
    # Like the list: a notification about a notebook the caller can no longer
    # open (or that their key does not reach) is not theirs to touch.
    notebook = await store.notification_notebook(principal.user_id, notification_id)
    if notebook and notebook not in await _readable(principal, [notebook]):
        raise NotFoundError("Notification not found")
    await store.mark_read(principal.user_id, notification_id)
    return NotificationsMarkedResponse()
