"""
The public, read-only view behind a share link (ADR-029; api/share_links.py).

``GET /api/shared/{token}`` needs no login: the token is the permission. The
password middleware lets only this GET through (``SHARED_PATH_PATTERNS`` in
api/main.py). Every answer, found or not, carries headers that keep it out of
search engines, caches and the Referer of links followed from the page, and
callers are rate-limited per address.
"""

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from api.api_rate_limit import share_link_rate_limiter
from api.login_rate_limit import client_key
from api.models_accounts import SharedView
from api.principal import link_principal, use_principal
from api.share_links import build_view, resolve_token
from open_notebook.collab.analytics import record_share_link_view
from open_notebook.exceptions import NotFoundError

router = APIRouter(tags=["shared"])

SHARED_PATH_PATTERNS = [r"/api/shared/onl_[A-Za-z0-9_-]{43}"]

PRIVATE_HEADERS = {
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
}

NOT_FOUND = "This link does not exist, was revoked or has expired."


@router.get("/shared/{token}", response_model=SharedView)
async def get_shared(token: str, request: Request, response: Response):
    """What the link shares, read only. Never credentials or other notebooks."""
    retry_after = share_link_rate_limiter.take(f"shared:{client_key(request)}")
    if retry_after:
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests. Try again shortly."},
            headers={**PRIVATE_HEADERS, "Retry-After": str(retry_after)},
        )
    row = await resolve_token(token)
    if row is None:
        return JSONResponse(
            status_code=404, content={"detail": NOT_FOUND}, headers=PRIVATE_HEADERS
        )
    try:
        # The link reads its one notebook, read-only, and nothing else.
        with use_principal(link_principal(str(row.get("notebook") or ""))):
            view = await build_view(row)
    except NotFoundError:
        return JSONResponse(
            status_code=404, content={"detail": NOT_FOUND}, headers=PRIVATE_HEADERS
        )
    # Counted per day, with nothing about the visitor (usage analytics).
    # A gallery entry is opened through its link, so it is counted here too.
    await record_share_link_view(
        str(row.get("id") or ""), str(row.get("notebook") or "")
    )
    for name, value in PRIVATE_HEADERS.items():
        response.headers[name] = value
    return view
