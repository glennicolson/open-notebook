"""Private podcast feeds: tokens, storage and the RSS document.

A podcast app can't send the app password, so a feed URL carries a long random
token instead. Rules this module enforces:

- the token is 32 random bytes (``secrets.token_urlsafe``), shown once when the
  feed is created or rotated;
- only its SHA-256 is stored (a database dump does not reveal working links);
- a presented token is hashed and compared in constant time;
- rotating replaces the hash, so the old link stops working at once; revoking
  deletes the feed.

There is one feed for every episode (scope ``all``) and one per notebook
(scope = the notebook record id).
"""

import hashlib
import hmac
import re
import secrets
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import format_datetime
from typing import Any, Dict, List, Optional

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError
from open_notebook.podcasts.mp3_duration import format_itunes_duration

SCOPE_ALL = "all"
ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"
ATOM_NS = "http://www.w3.org/2005/Atom"
CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"

# Shape of a token as generate_feed_token() makes it. Anything else is
# rejected before it is hashed or reaches the database.
FEED_TOKEN_PATTERN = r"[A-Za-z0-9_-]{40,64}"
_FEED_TOKEN_RE = re.compile(FEED_TOKEN_PATTERN)
# Record-id suffix of an episode (SurrealDB's generated ids are alphanumeric).
EPISODE_KEY_PATTERN = r"[A-Za-z0-9_-]{1,64}"
_EPISODE_KEY_RE = re.compile(EPISODE_KEY_PATTERN)

MAX_FEED_ITEMS = 200


def generate_feed_token() -> str:
    """A new unguessable feed token (256 bits of randomness, URL-safe)."""
    return secrets.token_urlsafe(32)


def hash_feed_token(token: str) -> str:
    """SHA-256 of a token. Tokens are high-entropy, so a plain hash is enough."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_well_formed_token(token: str) -> bool:
    return bool(_FEED_TOKEN_RE.fullmatch(token or ""))


def is_well_formed_episode_key(key: str) -> bool:
    return bool(_EPISODE_KEY_RE.fullmatch(key or ""))


def feed_scope(notebook_id: Optional[str]) -> str:
    """Scope string of the feed for a notebook (or for everything)."""
    if not notebook_id:
        return SCOPE_ALL
    notebook_id = str(notebook_id)
    if not notebook_id.startswith("notebook:"):
        raise InvalidInputError("A feed can only be scoped to a notebook")
    return notebook_id


@dataclass
class PodcastFeed:
    id: str
    scope: str
    notebook: Optional[str]
    token_hint: str
    created: Optional[datetime] = None
    updated: Optional[datetime] = None
    last_accessed: Optional[datetime] = None

    @classmethod
    def from_row(cls, row: Dict[str, Any]) -> "PodcastFeed":
        return cls(
            id=str(row["id"]),
            scope=str(row["scope"]),
            notebook=str(row["notebook"]) if row.get("notebook") else None,
            token_hint=str(row.get("token_hint") or ""),
            created=row.get("created"),
            updated=row.get("updated"),
            last_accessed=row.get("last_accessed"),
        )


async def list_feeds() -> List[PodcastFeed]:
    rows = await repo_query("SELECT * FROM podcast_feed ORDER BY created ASC")
    return [PodcastFeed.from_row(row) for row in rows]


async def create_or_rotate_feed(notebook_id: Optional[str]) -> tuple[PodcastFeed, str]:
    """Create the feed for a scope, or replace its token when it exists.

    Returns the feed and the new token. The token is not stored and cannot be
    read back later.
    """
    scope = feed_scope(notebook_id)
    token = generate_feed_token()
    values = {
        "scope": scope,
        "token_hash": hash_feed_token(token),
        "token_hint": token[-4:],
        "now": datetime.now(timezone.utc),
    }
    rows = await repo_query(
        "UPDATE podcast_feed SET token_hash = $token_hash, token_hint = $token_hint, "
        "updated = $now, last_accessed = NONE WHERE scope = $scope RETURN AFTER",
        values,
    )
    if not rows:
        rows = await repo_query(
            "CREATE podcast_feed SET scope = $scope, notebook = $notebook, "
            "token_hash = $token_hash, token_hint = $token_hint, "
            "created = $now, updated = $now",
            {
                **values,
                "notebook": ensure_record_id(scope) if scope != SCOPE_ALL else None,
            },
        )
    return PodcastFeed.from_row(rows[0]), token


async def rotate_feed(feed_id: str) -> Optional[tuple[PodcastFeed, str]]:
    """Replace a feed's token by feed id. None when the feed doesn't exist."""
    rows = await repo_query(
        "SELECT * FROM podcast_feed WHERE id = $id", {"id": ensure_record_id(feed_id)}
    )
    if not rows:
        return None
    feed = PodcastFeed.from_row(rows[0])
    return await create_or_rotate_feed(None if feed.scope == SCOPE_ALL else feed.scope)


async def revoke_feed(feed_id: str) -> bool:
    """Delete a feed. Its link stops working immediately."""
    rows = await repo_query(
        "DELETE podcast_feed WHERE id = $id RETURN BEFORE",
        {"id": ensure_record_id(feed_id)},
    )
    return bool(rows)


async def resolve_feed_token(token: str) -> Optional[PodcastFeed]:
    """Find the feed a presented token belongs to, or None.

    The lookup is by hash and the final comparison is constant-time, so the
    response time says nothing about how close a guess was.
    """
    if not is_well_formed_token(token):
        return None
    presented = hash_feed_token(token)
    rows = await repo_query(
        "SELECT * FROM podcast_feed WHERE token_hash = $hash LIMIT 1",
        {"hash": presented},
    )
    for row in rows:
        stored = str(row.get("token_hash") or "")
        if hmac.compare_digest(stored.encode("ascii"), presented.encode("ascii")):
            return PodcastFeed.from_row(row)
    return None


async def touch_feed(feed_id: str) -> None:
    """Record that a feed was fetched (shown in the UI). Best effort."""
    try:
        await repo_query(
            "UPDATE $id SET last_accessed = $now",
            {"id": ensure_record_id(feed_id), "now": datetime.now(timezone.utc)},
        )
    except Exception:
        pass


async def list_feed_episode_rows(feed: PodcastFeed) -> List[Dict[str, Any]]:
    """Episodes with audio that belong to a feed, newest first."""
    fields = "id, name, briefing, outline, audio_file, created, episode_profile.name AS profile_name, notebook"
    if feed.scope == SCOPE_ALL:
        return await repo_query(
            f"SELECT {fields} FROM episode WHERE audio_file != NONE "
            "ORDER BY created DESC LIMIT $limit",
            {"limit": MAX_FEED_ITEMS},
        )
    return await repo_query(
        f"SELECT {fields} FROM episode WHERE audio_file != NONE "
        "AND notebook = $notebook ORDER BY created DESC LIMIT $limit",
        {"notebook": ensure_record_id(feed.scope), "limit": MAX_FEED_ITEMS},
    )


async def get_feed_episode_row(
    feed: PodcastFeed, episode_key: str
) -> Optional[Dict[str, Any]]:
    """One episode, only if it belongs to the feed."""
    if not is_well_formed_episode_key(episode_key):
        return None
    rows = await repo_query(
        "SELECT id, name, audio_file, notebook FROM episode WHERE id = $id",
        {"id": ensure_record_id(f"episode:{episode_key}")},
    )
    if not rows:
        return None
    row = rows[0]
    if feed.scope != SCOPE_ALL and str(row.get("notebook") or "") != feed.scope:
        return None
    return row


def episode_key(episode_id: str) -> str:
    """Record-id suffix used in feed URLs (``episode:abc`` -> ``abc``)."""
    return str(episode_id).split(":", 1)[-1]


def describe_episode(row: Dict[str, Any]) -> str:
    """Plain-text show notes: the outline's segments, else the briefing."""
    outline = row.get("outline") or {}
    segments = outline.get("segments") if isinstance(outline, dict) else None
    lines: List[str] = []
    for segment in segments or []:
        if not isinstance(segment, dict):
            continue
        name = str(segment.get("name") or "").strip()
        description = str(segment.get("description") or "").strip()
        if name and description:
            lines.append(f"{name}: {description}")
        elif name or description:
            lines.append(name or description)
    if lines:
        return "\n".join(lines)[:4000]
    return str(row.get("briefing") or row.get("name") or "").strip()[:4000]


@dataclass
class FeedItem:
    guid: str
    title: str
    description: str
    audio_url: str
    audio_bytes: int
    published: datetime
    duration_seconds: Optional[int] = None
    audio_type: str = "audio/mpeg"


@dataclass
class FeedChannel:
    title: str
    description: str
    link: str
    self_url: str
    image_url: Optional[str] = None
    language: str = "en"
    author: str = "Open Notebook"


def _aware(value: Any) -> datetime:
    """Coerce a stored timestamp to an aware datetime (RSS dates need a zone)."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            value = None
    if not isinstance(value, datetime):
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _clean(text: str) -> str:
    """Drop characters XML 1.0 cannot carry (control bytes from model output)."""
    return "".join(
        ch for ch in text if ch in "\t\n\r" or (ord(ch) >= 0x20 and ord(ch) != 0x7F)
    )


def build_feed_xml(channel: FeedChannel, items: List[FeedItem]) -> bytes:
    """Render an RSS 2.0 document with the iTunes tags podcast apps expect."""
    ET.register_namespace("itunes", ITUNES_NS)
    ET.register_namespace("atom", ATOM_NS)
    ET.register_namespace("content", CONTENT_NS)

    rss = ET.Element("rss", {"version": "2.0"})
    node = ET.SubElement(rss, "channel")

    def add(parent: ET.Element, tag: str, text: Optional[str] = None, **attrs: str):
        child = ET.SubElement(parent, tag, attrs)
        if text is not None:
            child.text = _clean(text)
        return child

    add(node, "title", channel.title)
    add(node, "link", channel.link)
    add(node, "description", channel.description)
    add(node, "language", channel.language)
    add(node, "generator", "Open Notebook")
    add(
        node,
        f"{{{ATOM_NS}}}link",
        href=channel.self_url,
        rel="self",
        type="application/rss+xml",
    )
    add(node, f"{{{ITUNES_NS}}}author", channel.author)
    add(node, f"{{{ITUNES_NS}}}summary", channel.description)
    add(node, f"{{{ITUNES_NS}}}explicit", "false")
    add(node, f"{{{ITUNES_NS}}}type", "episodic")
    # A private feed must stay out of podcast directories.
    add(node, f"{{{ITUNES_NS}}}block", "Yes")
    add(node, f"{{{ITUNES_NS}}}category", text="Education")
    if channel.image_url:
        add(node, f"{{{ITUNES_NS}}}image", href=channel.image_url)
        image = add(node, "image")
        add(image, "url", channel.image_url)
        add(image, "title", channel.title)
        add(image, "link", channel.link)
    if items:
        add(node, "lastBuildDate", format_datetime(max(i.published for i in items)))

    for item in items:
        entry = add(node, "item")
        add(entry, "title", item.title)
        add(entry, "description", item.description)
        add(entry, "guid", item.guid, isPermaLink="false")
        add(entry, "pubDate", format_datetime(item.published))
        add(
            entry,
            "enclosure",
            url=item.audio_url,
            length=str(item.audio_bytes),
            type=item.audio_type,
        )
        add(entry, f"{{{ITUNES_NS}}}title", item.title)
        add(entry, f"{{{ITUNES_NS}}}summary", item.description)
        add(entry, f"{{{ITUNES_NS}}}explicit", "false")
        add(entry, f"{{{ITUNES_NS}}}episodeType", "full")
        if item.duration_seconds is not None:
            add(
                entry,
                f"{{{ITUNES_NS}}}duration",
                format_itunes_duration(item.duration_seconds),
            )
        if channel.image_url:
            add(entry, f"{{{ITUNES_NS}}}image", href=channel.image_url)

    ET.indent(rss)
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def published_at(row: Dict[str, Any]) -> datetime:
    return _aware(row.get("created"))
