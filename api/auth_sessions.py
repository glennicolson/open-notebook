"""
Server-side login sessions.

``POST /api/auth/login`` trades the shared password for a random session token.
The browser keeps the token, never the password, and sends it as
``Authorization: Bearer <token>``. Only a keyed hash of the token is stored
(``auth_session`` table, migration 30), so:

- a copy of the database does not let anyone sign in;
- sessions survive an API restart;
- changing ``OPEN_NOTEBOOK_PASSWORD`` invalidates every session, because the
  hash is HMAC-SHA256 keyed by the password.

Expiry is sliding: each use pushes ``expires_at`` forward by the session
lifetime (``OPEN_NOTEBOOK_SESSION_TTL_HOURS``, default 7 days), but never past
the session's absolute limit (``OPEN_NOTEBOOK_SESSION_MAX_DAYS``, default 30
days after sign-in), so a token that is used every day still runs out. A short
in-process cache keeps a validated session from costing a database round trip
on every request; ``revoke_session`` clears it, so logout is immediate in the
process that served it.
"""

import asyncio
import hashlib
import hmac
import os
import secrets
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from weakref import WeakValueDictionary

from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.utils.encryption import get_secret_from_env

# Marks a bearer value as a session token, so the middleware can tell it from
# a raw password without a database lookup.
SESSION_TOKEN_PREFIX = "ons_"

DEFAULT_SESSION_TTL_HOURS = 168.0  # 7 days
# However often it is used, a session ends this long after sign-in.
DEFAULT_SESSION_MAX_DAYS = 30.0
# Shortest lifetime accepted from the environment (5 minutes): anything lower
# would sign users out while they are still reading the page.
MIN_SESSION_TTL_SECONDS = 300

# How long a validated session is trusted without asking the database again.
# Also the granularity of the sliding expiry and the upper bound on how long a
# logout takes to reach another API process.
SESSION_CACHE_SECONDS = 30.0
# Upper bound on cached sessions; reaching it drops the cache, which only
# costs one database lookup per live session.
SESSION_CACHE_MAX_ENTRIES = 10_000

_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}


@dataclass
class _CachedSession:
    checked_at: float  # time.monotonic() of the last database confirmation
    expires_at: datetime
    user_id: Optional[str] = None


@dataclass(frozen=True)
class SessionInfo:
    """A live session: its record id and the user it belongs to (ADR-028)."""

    session_id: str
    # None for the login configured in the environment.
    user_id: Optional[str]


# The longest client description kept with a session (for the session list).
MAX_CLIENT_LENGTH = 200


_session_cache: Dict[str, _CachedSession] = {}
# One lookup at a time for each session. A page sends many requests at once,
# and SurrealDB refuses conflicting writes to the session's row.
_lookup_locks: "WeakValueDictionary[str, asyncio.Lock]" = WeakValueDictionary()
# Another API process can still write the same row: try again a few times.
CONFLICT_ATTEMPTS = 4
CONFLICT_DELAY_SECONDS = 0.02


def get_session_ttl_seconds() -> int:
    """Session lifetime in seconds, from OPEN_NOTEBOOK_SESSION_TTL_HOURS."""
    raw = (os.environ.get("OPEN_NOTEBOOK_SESSION_TTL_HOURS") or "").strip()
    hours = DEFAULT_SESSION_TTL_HOURS
    if raw:
        try:
            hours = float(raw)
        except ValueError:
            logger.warning(
                f"Invalid OPEN_NOTEBOOK_SESSION_TTL_HOURS={raw!r}; "
                f"using the default of {DEFAULT_SESSION_TTL_HOURS:g} hours"
            )
            hours = DEFAULT_SESSION_TTL_HOURS
    if hours <= 0:
        hours = DEFAULT_SESSION_TTL_HOURS
    return max(MIN_SESSION_TTL_SECONDS, int(hours * 3600))


def get_session_max_seconds() -> int:
    """
    Absolute session lifetime in seconds, from OPEN_NOTEBOOK_SESSION_MAX_DAYS:
    never shorter than one sliding period (``get_session_ttl_seconds``).
    """
    raw = (os.environ.get("OPEN_NOTEBOOK_SESSION_MAX_DAYS") or "").strip()
    days = DEFAULT_SESSION_MAX_DAYS
    if raw:
        try:
            days = float(raw)
        except ValueError:
            logger.warning(
                f"Invalid OPEN_NOTEBOOK_SESSION_MAX_DAYS={raw!r}; "
                f"using the default of {DEFAULT_SESSION_MAX_DAYS:g} days"
            )
            days = DEFAULT_SESSION_MAX_DAYS
    if days <= 0:
        days = DEFAULT_SESSION_MAX_DAYS
    return max(get_session_ttl_seconds(), int(days * 86400))


def password_bearer_allowed() -> bool:
    """
    Whether the raw password is still accepted as a bearer token.

    Deprecated compatibility path for API and MCP clients that predate login
    sessions. On by default for now; set OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER
    to false once every client signs in through POST /api/auth/login.
    """
    raw = (os.environ.get("OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER") or "").strip().lower()
    if raw in _FALSE_VALUES:
        return False
    if raw and raw not in _TRUE_VALUES:
        logger.warning(
            f"Invalid OPEN_NOTEBOOK_ALLOW_PASSWORD_BEARER={raw!r}; treating it as true"
        )
    return True


def configured_username() -> Optional[str]:
    """
    The username the login asks for, or None when only the password is used.

    Optional (``OPEN_NOTEBOOK_USERNAME``, or ``_FILE`` for a Docker secret) and
    only meaningful together with ``OPEN_NOTEBOOK_PASSWORD``. Still one shared
    login for the instance, not an account (ADR-024).
    """
    value = (get_secret_from_env("OPEN_NOTEBOOK_USERNAME") or "").strip()
    return value or None


def _normalize_username(value: str) -> bytes:
    # Typed on phones and by password managers: ignore case, surrounding
    # spaces and the composed/decomposed form of accented letters.
    return unicodedata.normalize("NFKC", value).strip().casefold().encode("utf-8")


def username_matches(given: Optional[str], expected: str) -> bool:
    """Constant-time comparison of a typed username with the configured one."""
    return hmac.compare_digest(
        _normalize_username(given or ""), _normalize_username(expected)
    )


def session_secret(password: str, username: Optional[str] = None) -> str:
    """
    The key sessions are hashed with (``hash_session_token``).

    The password alone when no username is configured, so existing sessions
    stay valid on upgrade. With a username it is part of the key: adding,
    changing or removing it signs every session out, like a password change.
    """
    if not username:
        return password
    return _normalize_username(username).decode("utf-8") + "\x00" + password


def looks_like_session_token(value: str) -> bool:
    """True for values shaped like a token issued by create_session()."""
    return value.startswith(SESSION_TOKEN_PREFIX) and value.isascii()


def hash_session_token(token: str, password: str) -> str:
    """
    Keyed hash under which a session is stored.

    HMAC-SHA256 with the password as key: the token is 256 bits of randomness,
    so no slow hash is needed, and keying by the password makes every stored
    session unusable the moment the password changes.
    """
    return hmac.new(
        password.encode("utf-8"), token.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _as_utc(value: object) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _remember(
    session_id: str, expires_at: datetime, user_id: Optional[str] = None
) -> None:
    if len(_session_cache) >= SESSION_CACHE_MAX_ENTRIES:
        _session_cache.clear()
    _session_cache[session_id] = _CachedSession(
        checked_at=time.monotonic(), expires_at=expires_at, user_id=user_id
    )


def _user_record(user_id: Optional[str]) -> Any:
    return ensure_record_id(user_id) if user_id else None


def clear_session_cache() -> None:
    """Forget every cached validation (tests, and after a password change)."""
    _session_cache.clear()


async def create_session(
    password: str,
    user_id: Optional[str] = None,
    method: str = "password",
    client: Optional[str] = None,
) -> Tuple[str, datetime]:
    """
    Create a session and return ``(token, expires_at)``.

    The token is shown to the caller once; only its hash is stored. Expired
    rows are purged on the way, so the table cannot grow without bound.
    ``user_id`` is the user it belongs to (None for the environment login),
    ``method`` how they signed in and ``client`` a description of the browser
    for the session list.
    """
    token = SESSION_TOKEN_PREFIX + secrets.token_urlsafe(32)
    session_id = hash_session_token(token, password)
    ttl = min(get_session_ttl_seconds(), get_session_max_seconds())

    await purge_expired_sessions()
    rows = await repo_query(
        "CREATE type::thing('auth_session', $id) "
        "SET expires_at = time::now() + <duration>$ttl, user = $user, "
        "method = $method, client = $client RETURN AFTER",
        {
            "id": session_id,
            "ttl": f"{ttl}s",
            "user": _user_record(user_id),
            "method": method,
            "client": (client or "")[:MAX_CLIENT_LENGTH] or None,
        },
    )
    expires_at = _as_utc(rows[0].get("expires_at")) if rows else None
    if expires_at is None:
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl)
    _remember(session_id, expires_at, user_id)
    return token, expires_at


async def validate_session(token: str, password: str) -> bool:
    """
    Whether ``token`` names a live session; a live one has its expiry extended.

    Raises whatever the database raises when it cannot be reached, so the
    caller can answer 503 instead of signing the user out.
    """
    return await lookup_session(token, password) is not None


async def lookup_session(token: str, password: str) -> Optional[SessionInfo]:
    """The live session behind ``token`` (expiry extended), or None."""
    if not looks_like_session_token(token):
        return None

    session_id = hash_session_token(token, password)
    cached = _cached_session(session_id)
    if cached is not None:
        return cached
    lock = _lookup_locks.get(session_id)
    if lock is None:
        lock = _lookup_locks[session_id] = asyncio.Lock()
    async with lock:
        # The request that held the lock has usually just looked it up.
        return _cached_session(session_id) or await _extend_session(session_id)


def _cached_session(session_id: str) -> Optional[SessionInfo]:
    """The session as validated a moment ago, or None when it must be looked up."""
    cached = _session_cache.get(session_id)
    if cached is None:
        return None
    fresh = time.monotonic() - cached.checked_at < SESSION_CACHE_SECONDS
    if not fresh or cached.expires_at <= datetime.now(timezone.utc):
        return None
    return SessionInfo(session_id=session_id, user_id=cached.user_id)


async def _query_with_retry(query: str, variables: Dict[str, Any]) -> Any:
    """``repo_query``, tried again when the write conflicted with another one."""
    for attempt in range(1, CONFLICT_ATTEMPTS + 1):
        try:
            return await repo_query(query, variables)
        except RuntimeError as e:
            if "can be retried" not in str(e) or attempt == CONFLICT_ATTEMPTS:
                raise
            await asyncio.sleep(CONFLICT_DELAY_SECONDS * attempt)


async def _extend_session(session_id: str) -> Optional[SessionInfo]:
    """Look the session up in the database and extend it, if it is live."""
    # Slide the expiry forward, but never past the absolute limit counted
    # from sign-in; a session past that limit is not live any more.
    rows = await _query_with_retry(
        "UPDATE type::thing('auth_session', $id) "
        "SET last_used = time::now(), expires_at = time::min(["
        "time::now() + <duration>$ttl, created + <duration>$max]) "
        "WHERE expires_at > time::now() AND created + <duration>$max > time::now() "
        "RETURN AFTER",
        {
            "id": session_id,
            "ttl": f"{get_session_ttl_seconds()}s",
            "max": f"{get_session_max_seconds()}s",
        },
    )
    expires_at = _as_utc(rows[0].get("expires_at")) if rows else None
    if expires_at is None:
        _session_cache.pop(session_id, None)
        return None

    user = rows[0].get("user")
    user_id = str(user) if user else None
    _remember(session_id, expires_at, user_id)
    return SessionInfo(session_id=session_id, user_id=user_id)


async def revoke_session(token: str, password: str) -> bool:
    """Delete the session behind ``token``. Returns whether one existed."""
    if not looks_like_session_token(token):
        return False
    session_id = hash_session_token(token, password)
    _session_cache.pop(session_id, None)
    rows = await repo_query(
        "DELETE type::thing('auth_session', $id) RETURN BEFORE",
        {"id": session_id},
    )
    return bool(rows)


async def revoke_all_sessions() -> int:
    """Delete every session of every user. Returns how many there were."""
    rows = await repo_query("DELETE auth_session RETURN BEFORE")
    clear_session_cache()
    return len(rows or [])


async def revoke_user_sessions(
    user_id: Optional[str], except_session: Optional[str] = None
) -> int:
    """
    Sign one user out everywhere (``user_id`` None: the environment login).
    ``except_session`` keeps that one session. Returns how many ended.
    """
    where = "user = $user" if user_id else "user = NONE"
    params: Dict[str, Any] = {"user": _user_record(user_id)}
    if except_session:
        where += " AND id != type::thing('auth_session', $keep)"
        params["keep"] = except_session
    rows = await repo_query(f"DELETE auth_session WHERE {where} RETURN BEFORE", params)
    for session_id, cached in list(_session_cache.items()):
        if cached.user_id == user_id and session_id != except_session:
            _session_cache.pop(session_id, None)
    return len(rows or [])


def _session_key(value: Any) -> str:
    raw = str(value or "")
    return raw.split(":", 1)[1] if ":" in raw else raw


async def list_user_sessions(user_id: Optional[str]) -> List[Dict[str, Any]]:
    """The live sessions of one user, newest first."""
    where = "user = $user" if user_id else "user = NONE"
    rows = await repo_query(
        f"SELECT id, created, last_used, expires_at, method, client FROM auth_session "
        f"WHERE {where} AND expires_at > time::now() ORDER BY last_used DESC",
        {"user": _user_record(user_id)},
    )
    sessions = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        sessions.append(
            {
                "id": _session_key(row.get("id")),
                "created": _as_utc(row.get("created")),
                "last_used": _as_utc(row.get("last_used")),
                "expires_at": _as_utc(row.get("expires_at")),
                "method": row.get("method") or "password",
                "client": row.get("client"),
            }
        )
    return sessions


async def revoke_user_session(user_id: Optional[str], session_id: str) -> bool:
    """End one session of a user. False when it is not theirs or gone."""
    where = "user = $user" if user_id else "user = NONE"
    rows = await repo_query(
        f"DELETE type::thing('auth_session', $id) WHERE {where} RETURN BEFORE",
        {"id": session_id, "user": _user_record(user_id)},
    )
    _session_cache.pop(session_id, None)
    return bool(rows)


async def purge_expired_sessions() -> None:
    """Remove expired sessions. Best effort: a failure never blocks a login."""
    try:
        await repo_query(
            "DELETE auth_session WHERE expires_at < time::now() RETURN NONE"
        )
    except Exception as e:
        logger.warning(f"Could not purge expired login sessions: {e}")
