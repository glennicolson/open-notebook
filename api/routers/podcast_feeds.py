"""Private podcast feeds.

Two routers:

- ``router`` (mounted under ``/api``, behind the password middleware) manages
  feeds: list, create or rotate, revoke.
- ``public_router`` (mounted at the root) serves what a podcast app fetches:
  the RSS document, the episode audio and the cover image. A podcast app
  cannot send an Authorization header, so these three routes are
  authenticated by the feed token in the path and by nothing else. They are
  the only routes ``PUBLIC_FEED_PATH_PATTERNS`` exempts from the password
  middleware, and only for GET and HEAD.
"""

import os
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, Response
from loguru import logger
from pydantic import BaseModel

from api.permissions import (
    NB_OWNER,
    Principal,
    caller,
    get_principal,
    notebook_roles,
    require_notebook_role,
)
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    NotFoundError,
    OpenNotebookError,
    PermissionDeniedError,
)
from open_notebook.podcasts import feeds
from open_notebook.podcasts.audio_paths import resolve_contained_audio_path
from open_notebook.podcasts.mp3_duration import estimate_mp3_duration

router = APIRouter()
public_router = APIRouter()

# Full-match patterns for the token-authenticated routes. Anything that is not
# exactly one of these shapes (a different prefix, an extra path segment, a
# ``..``, a token that is too short) stays behind the password middleware.
_TOKEN = feeds.FEED_TOKEN_PATTERN
PUBLIC_FEED_PATH_PATTERNS = [
    rf"/feeds/podcast/{_TOKEN}\.xml",
    rf"/feeds/podcast/{_TOKEN}/episodes/{feeds.EPISODE_KEY_PATTERN}\.mp3",
    rf"/feeds/podcast/{_TOKEN}/cover\.png",
]

_COVER_PATH = Path(__file__).resolve().parents[2] / "logo.png"
_FEED_NOT_FOUND = "Feed not found"
# The link is a secret: keep it out of shared caches and referrers.
_PRIVATE_HEADERS = {
    "Cache-Control": "private, max-age=300",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
}


def public_base_url(request: Request) -> str:
    """Base URL to build absolute feed links from.

    ``OPEN_NOTEBOOK_PUBLIC_URL`` wins (set it when the app sits behind a
    reverse proxy or a tunnel). Otherwise the address the request arrived at
    is used, honoring the forwarded headers the bundled Next.js proxy sets.
    """
    configured = (os.getenv("OPEN_NOTEBOOK_PUBLIC_URL") or "").strip().rstrip("/")
    if configured:
        parsed = urlparse(configured)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return configured
        logger.warning(
            "OPEN_NOTEBOOK_PUBLIC_URL is not an http(s) URL; using the request host"
        )
    scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    scheme = scheme.split(",")[0].strip().lower()
    if scheme not in ("http", "https"):
        scheme = "http"
    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
    )
    host = host.split(",")[0].strip()
    return f"{scheme}://{host}"


def feed_url(base_url: str, token: str) -> str:
    return f"{base_url}/feeds/podcast/{token}.xml"


class PodcastFeedResponse(BaseModel):
    id: str
    scope: str
    notebook_id: Optional[str] = None
    notebook_name: Optional[str] = None
    token_hint: str
    created: Optional[str] = None
    updated: Optional[str] = None
    last_accessed: Optional[str] = None
    # Present only in the response that creates or rotates the feed: the
    # token is not stored, so the link can't be shown again later.
    url: Optional[str] = None


class PodcastFeedCreate(BaseModel):
    notebook_id: Optional[str] = None


async def _notebook_names(notebook_ids: List[str]) -> dict:
    if not notebook_ids:
        return {}
    rows = await repo_query(
        "SELECT id, name FROM notebook WHERE id IN $ids",
        {"ids": [ensure_record_id(nid) for nid in notebook_ids]},
    )
    return {str(row["id"]): row.get("name") for row in rows}


def _to_response(
    feed: feeds.PodcastFeed, names: dict, url: Optional[str] = None
) -> PodcastFeedResponse:
    return PodcastFeedResponse(
        id=feed.id,
        scope=feed.scope,
        notebook_id=feed.notebook,
        notebook_name=names.get(feed.notebook) if feed.notebook else None,
        token_hint=feed.token_hint,
        created=str(feed.created) if feed.created else None,
        updated=str(feed.updated) if feed.updated else None,
        last_accessed=str(feed.last_accessed) if feed.last_accessed else None,
        url=url,
    )


def _is_full_admin(principal: Principal) -> bool:
    return principal.is_admin and principal.notebook_ids is None


async def _require_feed_manager(
    principal: Principal, notebook_id: Optional[str]
) -> None:
    """
    A feed hands out its episodes to anyone holding the link: the feed of
    everything is an admin's to manage, a notebook's feed its owner's.
    """
    principal = caller(principal)
    if notebook_id:
        await require_notebook_role(principal, notebook_id, NB_OWNER)
        return
    if not _is_full_admin(principal) or not principal.can_write:
        raise PermissionDeniedError("Only an admin can manage the feed of everything.")


async def _feed_by_id(principal: Principal, feed_id: str) -> feeds.PodcastFeed:
    rows = await repo_query(
        "SELECT * FROM podcast_feed WHERE id = $id",
        {"id": ensure_record_id(feed_id)},
    )
    if not rows:
        raise NotFoundError(_FEED_NOT_FOUND)
    feed = feeds.PodcastFeed.from_row(rows[0])
    try:
        await _require_feed_manager(principal, feed.notebook)
    except NotFoundError:
        raise NotFoundError(_FEED_NOT_FOUND)
    except PermissionDeniedError:
        if not feed.notebook and not caller(principal).is_admin:
            # Not an admin: the feed of everything is not theirs to see.
            raise NotFoundError(_FEED_NOT_FOUND)
        raise
    return feed


@router.get("/podcasts/feeds", response_model=List[PodcastFeedResponse])
async def list_podcast_feeds(principal: Principal = Depends(get_principal)):
    """List the feeds the caller manages (admins: all of them; others: the
    feeds of notebooks they own). Never returns a token or a link."""
    try:
        principal = caller(principal)
        all_feeds = await feeds.list_feeds()
        if not _is_full_admin(principal):
            roles = await notebook_roles(
                principal, [f.notebook for f in all_feeds if f.notebook]
            )
            all_feeds = [
                f for f in all_feeds if f.notebook and roles.get(f.notebook) == NB_OWNER
            ]
        names = await _notebook_names([f.notebook for f in all_feeds if f.notebook])
        return [_to_response(feed, names) for feed in all_feeds]
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error listing podcast feeds: {e}")
        raise OpenNotebookError("Failed to list podcast feeds") from e


@router.post("/podcasts/feeds", response_model=PodcastFeedResponse)
async def create_podcast_feed(
    payload: PodcastFeedCreate,
    request: Request,
    principal: Principal = Depends(get_principal),
):
    """Create the feed for everything or for one notebook.

    If the feed already exists its token is replaced (the old link stops
    working). The response carries the new link; it is shown only once.
    """
    await _require_feed_manager(principal, payload.notebook_id)
    try:
        names: dict = {}
        if payload.notebook_id:
            names = await _notebook_names([payload.notebook_id])
            if payload.notebook_id not in names:
                raise NotFoundError("Notebook not found")
        feed, token = await feeds.create_or_rotate_feed(payload.notebook_id)
        return _to_response(feed, names, feed_url(public_base_url(request), token))
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error creating podcast feed: {e}")
        raise OpenNotebookError("Failed to create podcast feed") from e


@router.post("/podcasts/feeds/{feed_id}/rotate", response_model=PodcastFeedResponse)
async def rotate_podcast_feed(
    feed_id: str, request: Request, principal: Principal = Depends(get_principal)
):
    """Replace a feed's link. Apps subscribed to the old link stop updating."""
    await _feed_by_id(principal, feed_id)
    try:
        rotated = await feeds.rotate_feed(feed_id)
        if rotated is None:
            raise NotFoundError(_FEED_NOT_FOUND)
        feed, token = rotated
        names = await _notebook_names([feed.notebook] if feed.notebook else [])
        return _to_response(feed, names, feed_url(public_base_url(request), token))
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error rotating podcast feed: {e}")
        raise OpenNotebookError("Failed to rotate podcast feed") from e


@router.delete("/podcasts/feeds/{feed_id}")
async def revoke_podcast_feed(
    feed_id: str, principal: Principal = Depends(get_principal)
):
    """Delete a feed. Its link stops working immediately."""
    await _feed_by_id(principal, feed_id)
    try:
        if not await feeds.revoke_feed(feed_id):
            raise NotFoundError(_FEED_NOT_FOUND)
        return {"message": "Feed revoked"}
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error revoking podcast feed: {e}")
        raise OpenNotebookError("Failed to revoke podcast feed") from e


# --- Token-authenticated routes (no password; see the module docstring) -----


async def _feed_for_token(token: str) -> feeds.PodcastFeed:
    """Resolve a token or answer 404.

    A wrong token, a revoked feed and a malformed token all get the same 404,
    so the response doesn't confirm that a feed ever existed.
    """
    feed = await feeds.resolve_feed_token(token)
    if feed is None:
        raise NotFoundError(_FEED_NOT_FOUND)
    return feed


@public_router.api_route(
    "/feeds/podcast/{token}.xml", methods=["GET", "HEAD"], include_in_schema=False
)
async def get_podcast_feed(token: str, request: Request):
    feed = await _feed_for_token(token)
    base_url = public_base_url(request)
    prefix = f"{base_url}/feeds/podcast/{token}"

    title = "Open Notebook"
    description = "Episodes generated in Open Notebook."
    if feed.notebook:
        name = (await _notebook_names([feed.notebook])).get(feed.notebook)
        if name:
            title = f"{name} · Open Notebook"
            description = f"Episodes generated from the notebook “{name}”."

    items: List[feeds.FeedItem] = []
    for row in await feeds.list_feed_episode_rows(feed):
        # Same containment rule as the in-app player: an audio_file that
        # escapes the podcasts folder is not listed, let alone served.
        audio_path = resolve_contained_audio_path(row.get("audio_file"))
        if audio_path is None or not audio_path.is_file():
            continue
        key = feeds.episode_key(str(row["id"]))
        if not feeds.is_well_formed_episode_key(key):
            continue
        items.append(
            feeds.FeedItem(
                guid=str(row["id"]),
                title=str(row.get("name") or "Episode"),
                description=feeds.describe_episode(row),
                audio_url=f"{prefix}/episodes/{key}.mp3",
                audio_bytes=audio_path.stat().st_size,
                published=feeds.published_at(row),
                duration_seconds=estimate_mp3_duration(audio_path),
            )
        )

    channel = feeds.FeedChannel(
        title=title,
        description=description,
        link=base_url,
        self_url=f"{prefix}.xml",
        image_url=f"{prefix}/cover.png" if _COVER_PATH.is_file() else None,
    )
    await feeds.touch_feed(feed.id)
    return Response(
        content=feeds.build_feed_xml(channel, items),
        media_type="application/rss+xml; charset=utf-8",
        headers=_PRIVATE_HEADERS,
    )


@public_router.api_route(
    "/feeds/podcast/{token}/episodes/{episode_key}.mp3",
    methods=["GET", "HEAD"],
    include_in_schema=False,
)
async def get_podcast_feed_audio(token: str, episode_key: str):
    feed = await _feed_for_token(token)
    row = await feeds.get_feed_episode_row(feed, episode_key)
    if row is None:
        raise NotFoundError("Episode not found")
    audio_path = resolve_contained_audio_path(row.get("audio_file"))
    if audio_path is None:
        logger.warning(
            f"Blocked feed audio outside the podcasts directory for episode "
            f"{row.get('id')}"
        )
        raise NotFoundError("Episode not found")
    if not audio_path.is_file():
        raise NotFoundError("Episode not found")
    # FileResponse answers Range requests (206 + Content-Range), which podcast
    # apps need to resume and seek.
    return FileResponse(
        audio_path,
        media_type="audio/mpeg",
        filename=f"{episode_key}.mp3",
        headers=_PRIVATE_HEADERS,
    )


@public_router.api_route(
    "/feeds/podcast/{token}/cover.png", methods=["GET", "HEAD"], include_in_schema=False
)
async def get_podcast_feed_cover(token: str):
    await _feed_for_token(token)
    if not _COVER_PATH.is_file():
        raise NotFoundError("Cover not found")
    return FileResponse(_COVER_PATH, media_type="image/png", headers=_PRIVATE_HEADERS)
