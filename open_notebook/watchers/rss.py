"""RSS and Atom feeds as a source of new links."""

import hashlib
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import httpx
from defusedxml import ElementTree as SafeET

from open_notebook.exceptions import ExternalServiceError
from open_notebook.utils.safe_http import safe_get
from open_notebook.watchers.types import Collected, SeenChecker, WatchItem

MAX_FEED_BYTES = 5 * 1024 * 1024


def _local(tag: Any) -> str:
    """Tag name without its XML namespace."""
    return str(tag).rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _child_text(node: Any, name: str) -> Optional[str]:
    for child in node:
        if _local(child.tag) == name and child.text and child.text.strip():
            return child.text.strip()
    return None


def _atom_link(node: Any) -> Optional[str]:
    fallback = None
    for child in node:
        if _local(child.tag) != "link":
            continue
        href = (child.get("href") or "").strip()
        if not href:
            continue
        rel = (child.get("rel") or "alternate").lower()
        if rel == "alternate":
            return href
        fallback = fallback or href
    return fallback


def parse_feed(document: bytes, feed_url: str = "") -> List[WatchItem]:
    """Parse RSS 2.0, RSS 1.0 (RDF) or Atom into items, in document order.

    Parsed with defusedxml: a feed is untrusted input, and the standard
    parser would expand entity bombs and external entities.
    """
    try:
        root = SafeET.fromstring(document)
    except Exception as e:
        raise ExternalServiceError(f"The feed is not valid XML: {e}") from e

    items: List[WatchItem] = []
    for node in root.iter():
        kind = _local(node.tag)
        if kind == "item":
            link = _child_text(node, "link")
            guid = _child_text(node, "guid")
        elif kind == "entry":
            link = _atom_link(node)
            guid = _child_text(node, "id")
        else:
            continue
        title = _child_text(node, "title")
        if link:
            link = urljoin(feed_url, link) if feed_url else link
        elif guid and guid.startswith(("http://", "https://")):
            link = guid
        external_id = guid or link
        if not external_id:
            if not title:
                continue
            external_id = "title:" + hashlib.sha256(title.encode()).hexdigest()[:32]
        items.append(WatchItem(external_id=external_id[:500], title=title, url=link))
    return items


async def collect_rss(
    config: Dict[str, Any],
    state: Dict[str, Any],
    max_items: int,
    seen: SeenChecker,
    client: Optional[httpx.AsyncClient] = None,
) -> Collected:
    """Fetch the feed and return what is new.

    On the first run only the newest ``max_items`` entries are added and the
    rest of the feed's backlog is recorded as seen: subscribing to a feed
    should not import its whole history.
    """
    url = str(config.get("url") or "")
    headers = {
        "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.5"
    }
    if state.get("etag"):
        headers["If-None-Match"] = str(state["etag"])
    if state.get("last_modified"):
        headers["If-Modified-Since"] = str(state["last_modified"])

    response = await safe_get(
        url, "RSS feed", client=client, headers=headers, max_bytes=MAX_FEED_BYTES
    )
    if response.status_code == 304:
        return Collected(state=dict(state))

    entries = parse_feed(response.content, url)
    already = await seen([entry.external_id for entry in entries])
    fresh: List[WatchItem] = []
    known = set(already)
    for entry in entries:
        if entry.external_id in known:
            continue
        known.add(entry.external_id)
        fresh.append(entry)

    new_state = {
        "initialized": True,
        "etag": response.headers.get("etag"),
        "last_modified": response.headers.get("last-modified"),
    }
    with_link = [entry for entry in fresh if entry.url]
    without_link = [entry for entry in fresh if not entry.url]
    if not state.get("initialized"):
        return Collected(
            items=with_link[:max_items],
            mark_seen=with_link[max_items:] + without_link,
            state=new_state,
        )
    # Later runs: anything over the cap stays unseen and is picked up by the
    # next run, so the validators are only stored once nothing is left over.
    if len(with_link) > max_items:
        new_state["etag"] = None
        new_state["last_modified"] = None
    return Collected(
        items=with_link[:max_items], mark_seen=without_link, state=new_state
    )
