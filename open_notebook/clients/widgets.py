"""Embeddable chat widgets: keys, origins, limits and usage (ADR-041).

A widget lets visitors of another website ask questions of ONE notebook. Its
key is necessarily public (it sits in that site's HTML), so the key alone
grants very little:

- it can only ask questions of its own notebook, read-only; it cannot list,
  read, add or change anything, and answers name cited sources by title only;
- the browser's ``Origin`` must be one of the widget's allowed origins;
- it is rate limited per widget and per visitor address, with a daily cap
  that survives restarts;
- only the SHA-256 of the key is stored; rotating replaces it, deleting the
  widget revokes it at once.
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from open_notebook.clients.rate_limit import SlidingWindowLimiter
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    AuthenticationError,
    InvalidInputError,
    NotFoundError,
    RateLimitError,
)

KEY_PREFIX = "onw_"
KEY_PATTERN = r"onw_[A-Za-z0-9_-]{40,64}"
_KEY_RE = re.compile(KEY_PATTERN)
MAX_ORIGINS = 20
MIN_RATE, MAX_RATE = 1, 120
MIN_DAILY, MAX_DAILY = 1, 100_000
PER_VISITOR_PER_MINUTE = 6

limiter = SlidingWindowLimiter()


def generate_widget_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_widget_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def is_well_formed_key(key: Optional[str]) -> bool:
    return bool(_KEY_RE.fullmatch(key or ""))


def normalize_origin(value: str) -> str:
    """`https://Example.com:443/path` -> `https://example.com`.

    Raises InvalidInputError for anything that is not an http(s) origin.
    """
    raw = (value or "").strip()
    if raw == "*":
        raise InvalidInputError("List each website origin; '*' is not allowed")
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise InvalidInputError(f"Not a web origin: {raw!r}")
    if parts.username or parts.password:
        raise InvalidInputError(f"Not a web origin: {raw!r}")
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    default = 443 if parts.scheme == "https" else 80
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != default else "")


def normalize_origins(values: List[str]) -> List[str]:
    origins = list(dict.fromkeys(normalize_origin(v) for v in values if v.strip()))
    if not origins:
        raise InvalidInputError("Add at least one website origin")
    if len(origins) > MAX_ORIGINS:
        raise InvalidInputError(f"At most {MAX_ORIGINS} origins per widget")
    return origins


@dataclass
class Widget:
    id: str
    name: str
    notebook: str
    key_hint: str
    allowed_origins: List[str] = field(default_factory=list)
    title: Optional[str] = None
    welcome_message: Optional[str] = None
    rate_limit_per_minute: int = 10
    daily_limit: int = 500
    usage_count: int = 0
    usage_day: Optional[str] = None
    usage_day_count: int = 0
    last_used: Optional[datetime] = None
    created: Optional[datetime] = None
    created_by: Optional[str] = None
    notebook_name: str = ""

    @classmethod
    def from_row(cls, row: Dict[str, Any]) -> "Widget":
        return cls(
            id=str(row["id"]),
            name=str(row.get("name") or ""),
            notebook=str(row.get("notebook") or ""),
            key_hint=str(row.get("key_hint") or ""),
            allowed_origins=list(row.get("allowed_origins") or []),
            title=row.get("title"),
            welcome_message=row.get("welcome_message"),
            rate_limit_per_minute=int(row.get("rate_limit_per_minute") or 10),
            daily_limit=int(row.get("daily_limit") or 500),
            usage_count=int(row.get("usage_count") or 0),
            usage_day=row.get("usage_day"),
            usage_day_count=int(row.get("usage_day_count") or 0),
            last_used=row.get("last_used"),
            created=row.get("created"),
            created_by=str(row["created_by"]) if row.get("created_by") else None,
            notebook_name=str(row.get("notebook_name") or ""),
        )

    def used_today(self, today: str) -> int:
        return self.usage_day_count if self.usage_day == today else 0


_SELECT = "SELECT *, notebook.name AS notebook_name FROM client_widget"


def _check_limits(rate: Optional[int], daily: Optional[int]) -> None:
    if rate is not None and not MIN_RATE <= rate <= MAX_RATE:
        raise InvalidInputError(
            f"Requests per minute must be between {MIN_RATE} and {MAX_RATE}"
        )
    if daily is not None and not MIN_DAILY <= daily <= MAX_DAILY:
        raise InvalidInputError(
            f"The daily limit must be between {MIN_DAILY} and {MAX_DAILY}"
        )


async def list_widgets() -> List[Widget]:
    rows = await repo_query(f"{_SELECT} ORDER BY created DESC")
    return [Widget.from_row(r) for r in rows]


async def get_widget(widget_id: str) -> Widget:
    if not widget_id.startswith("client_widget:"):
        widget_id = f"client_widget:{widget_id}"
    rows = await repo_query(
        f"{_SELECT} WHERE id = $id", {"id": ensure_record_id(widget_id)}
    )
    if not rows:
        raise NotFoundError("Widget not found")
    return Widget.from_row(rows[0])


async def create_widget(
    *,
    name: str,
    notebook_id: str,
    allowed_origins: List[str],
    title: Optional[str] = None,
    welcome_message: Optional[str] = None,
    rate_limit_per_minute: int = 10,
    daily_limit: int = 500,
    created_by: Optional[str] = None,
) -> tuple[Widget, str]:
    """Create a widget. Returns it and its key, which is not stored."""
    from open_notebook.clients.capture import require_notebook

    if not (name or "").strip():
        raise InvalidInputError("Give the widget a name")
    _check_limits(rate_limit_per_minute, daily_limit)
    origins = normalize_origins(allowed_origins)
    notebook = await require_notebook(notebook_id)
    key = generate_widget_key()
    rows = await repo_query(
        "CREATE client_widget CONTENT $data RETURN AFTER",
        {
            "data": {
                "name": name.strip()[:100],
                "notebook": ensure_record_id(str(notebook.id)),
                "key_hash": hash_widget_key(key),
                "key_hint": key[-4:],
                "allowed_origins": origins,
                "title": (title or "").strip()[:100] or None,
                "welcome_message": (welcome_message or "").strip()[:500] or None,
                "rate_limit_per_minute": rate_limit_per_minute,
                "daily_limit": daily_limit,
                "created_by": created_by,
            }
        },
    )
    return await get_widget(str(rows[0]["id"])), key


async def update_widget(widget_id: str, changes: Dict[str, Any]) -> Widget:
    widget = await get_widget(widget_id)
    data: Dict[str, Any] = {}
    if "name" in changes and changes["name"] is not None:
        if not str(changes["name"]).strip():
            raise InvalidInputError("Give the widget a name")
        data["name"] = str(changes["name"]).strip()[:100]
    if "allowed_origins" in changes and changes["allowed_origins"] is not None:
        data["allowed_origins"] = normalize_origins(changes["allowed_origins"])
    for key, limit in (("title", 100), ("welcome_message", 500)):
        if key in changes:
            data[key] = (changes[key] or "").strip()[:limit] or None
    _check_limits(changes.get("rate_limit_per_minute"), changes.get("daily_limit"))
    for key in ("rate_limit_per_minute", "daily_limit"):
        if changes.get(key) is not None:
            data[key] = int(changes[key])
    if data:
        data["updated"] = datetime.now(timezone.utc)
        await repo_query(
            "UPDATE $id MERGE $data", {"id": ensure_record_id(widget.id), "data": data}
        )
    return await get_widget(widget.id)


async def rotate_key(widget_id: str) -> tuple[Widget, str]:
    widget = await get_widget(widget_id)
    key = generate_widget_key()
    await repo_query(
        "UPDATE $id SET key_hash = $hash, key_hint = $hint, updated = time::now()",
        {
            "id": ensure_record_id(widget.id),
            "hash": hash_widget_key(key),
            "hint": key[-4:],
        },
    )
    return await get_widget(widget.id), key


async def delete_widget(widget_id: str) -> None:
    widget = await get_widget(widget_id)
    await repo_query("DELETE $id", {"id": ensure_record_id(widget.id)})


# --- public side ---------------------------------------------------------


async def authenticate(key: Optional[str], origin: Optional[str]) -> Widget:
    """The widget a visitor's request is for, or AuthenticationError.

    Every failure gives the same answer, so a caller cannot tell a wrong key
    from a wrong origin.
    """
    denied = AuthenticationError("This chat widget is not available here")
    if not is_well_formed_key(key) or not origin:
        raise denied
    try:
        normalized = normalize_origin(origin)
    except InvalidInputError:
        raise denied
    rows = await repo_query(
        f"{_SELECT} WHERE key_hash = $hash LIMIT 1",
        {"hash": hash_widget_key(key or "")},
    )
    if not rows:
        raise denied
    widget = Widget.from_row(rows[0])
    stored = rows[0].get("key_hash") or ""
    if not hmac.compare_digest(stored, hash_widget_key(key or "")):
        raise denied  # pragma: no cover - the query already matched
    if normalized not in widget.allowed_origins:
        raise denied
    return widget


def enforce_rate_limits(widget: Widget, visitor: str, today: str) -> None:
    """Raise RateLimitError when the widget or the visitor is over a limit."""
    if widget.used_today(today) >= widget.daily_limit:
        raise RateLimitError(
            "This chat has answered all the questions it can today. Try again tomorrow.",
            retry_after=3600,
        )
    wait = limiter.check(f"w:{widget.id}", widget.rate_limit_per_minute)
    if wait:
        raise RateLimitError(
            "Too many questions right now. Try again shortly.", retry_after=wait
        )
    wait = limiter.check(f"v:{widget.id}:{visitor}", PER_VISITOR_PER_MINUTE)
    if wait:
        raise RateLimitError(
            "Too many questions right now. Try again shortly.", retry_after=wait
        )


async def record_use(widget: Widget, today: str) -> None:
    """Count one answered question (total and for today)."""
    await repo_query(
        "UPDATE $id SET usage_count += 1, last_used = time::now(), "
        "usage_day_count = IF usage_day = $today THEN usage_day_count + 1 ELSE 1 END, "
        "usage_day = $today",
        {"id": ensure_record_id(widget.id), "today": today},
    )
