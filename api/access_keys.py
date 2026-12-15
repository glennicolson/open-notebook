"""
Access keys for agents and API clients (ADR-028).

An access key is a long-lived bearer token, ``onk_`` followed by 43 URL-safe
characters (256 bits). It is shown once when created; the record id of the
``access_key`` row (migration 43) is its SHA-256, so the database never holds
the key itself. Send it as ``Authorization: Bearer onk_...`` wherever a session
token is accepted.

A key belongs to a user (or, with ``user`` NONE, to the login configured in
the environment) and is never worth more than that user:

- scopes ``read`` / ``write`` / ``admin``, limited by the user's role
  (``SCOPES_FOR_ROLE``) when it is created *and* every time it is used, so
  demoting a user narrows their keys at once;
- optionally a list of notebooks: anything else is out of reach;
- an optional expiry;
- it stops working when the user is disabled or deleted.

Whatever its scopes, a key cannot manage users, keys, the login, passkeys,
credentials, backups or restore (api/auth.py, ``KEY_FORBIDDEN_PREFIXES``): a
stolen key must not be able to make itself permanent or take the instance.
"""

import hashlib
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

from loguru import logger

from api.principal import (
    KIND_ACCESS_KEY,
    ROLE_ADMIN,
    SCOPE_READ,
    SCOPES,
    SCOPES_FOR_ROLE,
    Principal,
)
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError, NotFoundError

ACCESS_KEY_PREFIX = "onk_"
MAX_KEYS_PER_USER = 50
MAX_NAME_LENGTH = 60
# How long a validated key is trusted without asking the database again, and
# how often its last-used time is written.
KEY_CACHE_SECONDS = 30.0
LAST_USED_RESOLUTION_SECONDS = 60.0


def looks_like_access_key(value: str) -> bool:
    return value.startswith(ACCESS_KEY_PREFIX) and value.isascii()


def key_record_id(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _as_utc(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class AccessKey:
    id: str
    name: str
    user_id: Optional[str]
    hint: str
    scopes: Tuple[str, ...]
    notebook_ids: Optional[Tuple[str, ...]]
    expires_at: Optional[datetime]
    created: Optional[datetime]
    last_used: Optional[datetime]

    @property
    def expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= datetime.now(
            timezone.utc
        )


def _short_id(value: Any) -> str:
    raw = str(value or "")
    return raw.split(":", 1)[1] if raw.startswith("access_key:") else raw


def key_from_row(row: Dict[str, Any]) -> AccessKey:
    notebooks = row.get("notebooks")
    return AccessKey(
        id=_short_id(row.get("id")),
        name=str(row.get("name") or ""),
        user_id=str(row["user"]) if row.get("user") else None,
        hint=str(row.get("hint") or ""),
        scopes=tuple(s for s in (row.get("scopes") or []) if s in SCOPES),
        notebook_ids=tuple(str(n) for n in notebooks)
        if isinstance(notebooks, list)
        else None,
        expires_at=_as_utc(row.get("expires_at")),
        created=_as_utc(row.get("created")),
        last_used=_as_utc(row.get("last_used")),
    )


def clean_scopes(scopes: Sequence[str], role: str) -> List[str]:
    """The scopes a key of a user with ``role`` asks for, checked."""
    wanted = {s for s in scopes if s}
    unknown = wanted - set(SCOPES)
    if unknown:
        raise InvalidInputError(f"Unknown scope: {sorted(unknown)[0]}")
    wanted.add(SCOPE_READ)
    allowed = SCOPES_FOR_ROLE.get(role, frozenset())
    if not wanted <= allowed:
        raise InvalidInputError(
            "A key cannot do more than its account: pick fewer scopes."
        )
    return [s for s in SCOPES if s in wanted]


def clean_key_name(name: Optional[str]) -> str:
    value = " ".join((name or "").split())
    if not value:
        raise InvalidInputError("Give the key a name, so you know what uses it.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise InvalidInputError("The name contains characters that are not allowed.")
    return value[:MAX_NAME_LENGTH]


def _user(user_id: Optional[str]) -> Any:
    return ensure_record_id(user_id) if user_id else None


async def create_access_key(
    user_id: Optional[str],
    role: str,
    name: str,
    scopes: Sequence[str],
    notebook_ids: Optional[Sequence[str]] = None,
    expires_at: Optional[datetime] = None,
) -> Tuple[AccessKey, str]:
    """
    Create a key and return it with the token. The token is not stored and
    cannot be shown again. The caller has checked that the user may reach
    every notebook in ``notebook_ids``.
    """
    label = clean_key_name(name)
    chosen = clean_scopes(scopes, role)
    if expires_at is not None:
        expires_at = _as_utc(expires_at)
        if expires_at is None or expires_at <= datetime.now(timezone.utc):
            raise InvalidInputError("The expiry must be in the future.")
    existing = await list_access_keys(user_id)
    if len(existing) >= MAX_KEYS_PER_USER:
        raise InvalidInputError(
            f"An account can have at most {MAX_KEYS_PER_USER} access keys."
        )
    notebooks = None
    if notebook_ids is not None:
        if not notebook_ids:
            raise InvalidInputError("Pick at least one notebook, or allow all.")
        notebooks = [ensure_record_id(n) for n in dict.fromkeys(notebook_ids)]

    token = ACCESS_KEY_PREFIX + secrets.token_urlsafe(32)
    rows = await repo_query(
        "CREATE type::thing('access_key', $id) SET name = $name, user = $user, "
        "hint = $hint, scopes = $scopes, notebooks = $notebooks, "
        "expires_at = $expires RETURN AFTER",
        {
            "id": key_record_id(token),
            "name": label,
            "user": _user(user_id),
            "hint": token[-4:],
            "scopes": chosen,
            "notebooks": notebooks,
            "expires": expires_at,
        },
    )
    logger.info(f"An access key named {label!r} was created.")
    return key_from_row(rows[0]), token


async def list_access_keys(
    user_id: Optional[str], everyone: bool = False
) -> List[AccessKey]:
    """The keys of one user (None: the environment login), or every key."""
    if everyone:
        rows = await repo_query("SELECT * FROM access_key ORDER BY created DESC")
    elif user_id:
        rows = await repo_query(
            "SELECT * FROM access_key WHERE user = $user ORDER BY created DESC",
            {"user": _user(user_id)},
        )
    else:
        rows = await repo_query(
            "SELECT * FROM access_key WHERE user = NONE ORDER BY created DESC"
        )
    return [key_from_row(r) for r in rows if isinstance(r, dict)]


async def get_access_key(key_id: str) -> Optional[AccessKey]:
    rows = await repo_query(
        "SELECT * FROM type::thing('access_key', $id)", {"id": _short_id(key_id)}
    )
    return key_from_row(rows[0]) if rows and isinstance(rows[0], dict) else None


async def revoke_access_key(key_id: str) -> AccessKey:
    key = await get_access_key(key_id)
    if key is None:
        raise NotFoundError("Access key not found")
    await repo_query(
        "DELETE type::thing('access_key', $id) RETURN NONE", {"id": key.id}
    )
    forget_cached_keys()
    return key


# --- using a key ------------------------------------------------------------------


@dataclass
class _Cached:
    checked_at: float
    principal: Optional[Principal]
    last_written: float


_cache: Dict[str, _Cached] = {}


def forget_cached_keys() -> None:
    _cache.clear()


async def _principal_for(key: AccessKey, from_environment: bool) -> Optional[Principal]:
    from api import users

    if key.expired:
        return None
    if from_environment:
        if key.user_id is not None:
            return None
        role, user_id, username, display = ROLE_ADMIN, None, None, None
    else:
        if key.user_id is None:
            return None
        user = await users.get_user_cached(key.user_id)
        if user is None or user.disabled:
            return None
        role, user_id, username, display = (
            user.role,
            user.id,
            user.username,
            user.name,
        )
    scopes: FrozenSet[str] = frozenset(key.scopes) & SCOPES_FOR_ROLE.get(
        role, frozenset()
    )
    if not scopes:
        return None
    return Principal(
        kind=KIND_ACCESS_KEY,
        role=role,
        user_id=user_id,
        username=username,
        display_name=display,
        key_id=key.id,
        scopes=scopes,
        notebook_ids=frozenset(key.notebook_ids)
        if key.notebook_ids is not None
        else None,
    )


async def authenticate_access_key(
    token: str, from_environment: bool
) -> Tuple[Optional[Principal], bool]:
    """
    The caller an access key stands for, or None. The second value is True
    when this is the first use of the key today (for the audit log).

    ``from_environment``: the login in force is the environment one; only its
    keys (user NONE) work then, and only users' keys otherwise.
    Raises what the database raises.
    """
    if not looks_like_access_key(token):
        return None, False
    key_id = key_record_id(token)
    now = time.monotonic()
    cached = _cache.get(key_id)
    if cached is not None and now - cached.checked_at < KEY_CACHE_SECONDS:
        principal = cached.principal
        if (
            principal is not None
            and now - cached.last_written > LAST_USED_RESOLUTION_SECONDS
        ):
            cached.last_written = now
            await _touch(key_id)
        return principal, False

    key = await get_access_key(key_id)
    principal = await _principal_for(key, from_environment) if key else None
    first_today = False
    if principal is not None and key is not None:
        today = datetime.now(timezone.utc).date()
        first_today = key.last_used is None or key.last_used.date() != today
        await _touch(key_id)
    if len(_cache) > 1000:
        _cache.clear()
    _cache[key_id] = _Cached(checked_at=now, principal=principal, last_written=now)
    return principal, first_today


async def _touch(key_id: str) -> None:
    try:
        await repo_query(
            "UPDATE type::thing('access_key', $id) SET last_used = time::now() "
            "RETURN NONE",
            {"id": key_id},
        )
    except Exception as e:
        logger.warning(f"Could not record when an access key was used: {e}")
