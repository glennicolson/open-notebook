"""
User accounts (ADR-028).

Each person who signs in has a ``user`` record (migration 43): a username, a
display name, an optional e-mail address (used to match single sign-on), a
role (admin, editor or viewer), a disabled flag and, once set, a salted scrypt
hash of the password (``api.auth_login.hash_password``). A new user, or one
whose password an admin reset, has no password but a one-time setup code
instead: the admin hands it over, the user picks a password with it.

Only a SHA-256 of a setup code is stored. Codes run out after
``SETUP_CODE_DAYS`` days and work once.
"""

import asyncio
import hashlib
import hmac
import secrets
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from api.principal import ROLE_ADMIN, ROLES
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    AuthenticationError,
    ConflictError,
    InvalidInputError,
    NotFoundError,
)

SETUP_CODE_DAYS = 7
MAX_DISPLAY_NAME_LENGTH = 80
MAX_EMAIL_LENGTH = 254
# How long the middleware trusts a user record it read (role, disabled).
# Changes made through the API clear it at once in the process that made them.
USER_CACHE_SECONDS = 5.0


def username_key(username: str) -> str:
    """The form usernames are compared and kept unique in (case, accents, spaces)."""
    return unicodedata.normalize("NFKC", username or "").strip().casefold()


def _hash_code(code: str) -> str:
    return hashlib.sha256(("setup\x00" + (code or "").strip()).encode()).hexdigest()


def _as_utc(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class User:
    id: str
    username: str
    display_name: str
    role: str
    disabled: bool
    email: Optional[str] = None
    password_hash: Optional[str] = None
    setup_code_hash: Optional[str] = None
    setup_code_expires: Optional[datetime] = None
    created: Optional[datetime] = None
    last_login: Optional[datetime] = None
    totp_enabled: bool = False
    oidc_subject: Optional[str] = None

    @property
    def has_password(self) -> bool:
        return bool(self.password_hash)

    @property
    def setup_pending(self) -> bool:
        expires = self.setup_code_expires
        return bool(
            self.setup_code_hash
            and expires is not None
            and expires > datetime.now(timezone.utc)
        )

    @property
    def name(self) -> str:
        return self.display_name or self.username


def user_from_row(row: Dict[str, Any]) -> User:
    return User(
        id=str(row.get("id")),
        username=str(row.get("username") or ""),
        display_name=str(row.get("display_name") or ""),
        role=str(row.get("role") or "viewer"),
        disabled=bool(row.get("disabled")),
        email=row.get("email") if isinstance(row.get("email"), str) else None,
        password_hash=row.get("password_hash")
        if isinstance(row.get("password_hash"), str)
        else None,
        setup_code_hash=row.get("setup_code_hash")
        if isinstance(row.get("setup_code_hash"), str)
        else None,
        setup_code_expires=_as_utc(row.get("setup_code_expires")),
        created=_as_utc(row.get("created")),
        last_login=_as_utc(row.get("last_login")),
        totp_enabled=bool(row.get("totp_enabled")),
        oidc_subject=row.get("oidc_subject")
        if isinstance(row.get("oidc_subject"), str)
        else None,
    )


# --- reading ---------------------------------------------------------------------


def _user_record(user_id: str) -> Any:
    value = (user_id or "").strip()
    if not value.startswith("user:"):
        value = f"user:{value}"
    try:
        return ensure_record_id(value)
    except Exception:
        raise NotFoundError("User not found")


async def get_user(user_id: str) -> Optional[User]:
    rows = await repo_query("SELECT * FROM $id", {"id": _user_record(user_id)})
    row = rows[0] if rows else None
    return user_from_row(row) if isinstance(row, dict) else None


async def require_user(user_id: str) -> User:
    user = await get_user(user_id)
    if user is None:
        raise NotFoundError("User not found")
    return user


_cache: Dict[str, Tuple[float, Optional[User]]] = {}


def forget_cached_user(user_id: Optional[str] = None) -> None:
    if user_id is None:
        _cache.clear()
    else:
        _cache.pop(str(user_id), None)


async def get_user_cached(user_id: str) -> Optional[User]:
    """The user for an authenticated request; cached for a few seconds."""
    now = time.monotonic()
    hit = _cache.get(user_id)
    if hit is not None and now - hit[0] < USER_CACHE_SECONDS:
        return hit[1]
    user = await get_user(user_id)
    if len(_cache) > 1000:
        _cache.clear()
    _cache[user_id] = (now, user)
    return user


async def list_users() -> List[User]:
    rows = await repo_query("SELECT * FROM user ORDER BY created ASC")
    return [user_from_row(row) for row in rows if isinstance(row, dict)]


async def count_users() -> int:
    rows = await repo_query("SELECT count() AS n FROM user GROUP ALL")
    first = rows[0] if rows else None
    count = first.get("n", 0) if isinstance(first, dict) else 0
    return count if isinstance(count, int) else 0


async def find_by_username(username: Optional[str]) -> Optional[User]:
    key = username_key(username or "")
    if not key:
        return None
    rows = await repo_query(
        "SELECT * FROM user WHERE username_key = $key LIMIT 1", {"key": key}
    )
    if rows and isinstance(rows[0], dict):
        return user_from_row(rows[0])
    # Records written by a migration normalise in SurrealQL, which differs
    # from Python's casefold for a few letters: compare the slow way.
    for user in await list_users():
        if hmac.compare_digest(username_key(user.username).encode(), key.encode()):
            return user
    return None


async def find_by_email(email: str) -> List[User]:
    value = (email or "").strip().lower()
    if not value:
        return []
    return [u for u in await list_users() if (u.email or "").lower() == value]


async def enabled_admin_ids() -> List[str]:
    return [u.id for u in await list_users() if u.role == ROLE_ADMIN and not u.disabled]


# --- checks -------------------------------------------------------------------


def clean_display_name(value: Optional[str]) -> str:
    text = " ".join((value or "").split())
    if any(unicodedata.category(ch).startswith("C") for ch in text):
        raise InvalidInputError(
            "The display name contains a character that is not text."
        )
    if len(text) > MAX_DISPLAY_NAME_LENGTH:
        raise InvalidInputError(
            f"The display name can be at most {MAX_DISPLAY_NAME_LENGTH} characters."
        )
    return text


def clean_email(value: Optional[str]) -> Optional[str]:
    text = (value or "").strip()
    if not text:
        return None
    if (
        len(text) > MAX_EMAIL_LENGTH
        or text.count("@") != 1
        or any(ch.isspace() for ch in text)
        or not all(text.split("@"))
    ):
        raise InvalidInputError("The e-mail address is not valid.")
    return text.lower()


def clean_role(value: str) -> str:
    if value not in ROLES:
        raise InvalidInputError("The role must be admin, editor or viewer.")
    return value


# --- changing -------------------------------------------------------------------


def new_setup_code() -> str:
    return secrets.token_urlsafe(18)


async def create_user(
    username: str,
    role: str,
    display_name: Optional[str] = None,
    email: Optional[str] = None,
    password: Optional[str] = None,
    with_setup_code: bool = True,
    oidc_subject: Optional[str] = None,
) -> Tuple[User, Optional[str]]:
    """
    Create a user. Returns it and, unless a password was given or
    ``with_setup_code`` is off, the one-time setup code (shown once).
    """
    from api.auth_login import check_new_password, clean_username, hash_password

    name = clean_username(username)
    if await find_by_username(name) is not None:
        raise ConflictError("That username is taken.")
    data: Dict[str, Any] = {
        "username": name,
        "username_key": username_key(name),
        "display_name": clean_display_name(display_name) or name,
        "role": clean_role(role),
        "disabled": False,
    }
    mail = clean_email(email)
    if mail:
        data["email"] = mail
    if oidc_subject:
        data["oidc_subject"] = oidc_subject
    code: Optional[str] = None
    if password:
        secret = check_new_password(password, name)
        data["password_hash"] = await asyncio.to_thread(hash_password, secret)
    elif with_setup_code:
        code = new_setup_code()
        data["setup_code_hash"] = _hash_code(code)
        data["setup_code_expires"] = datetime.now(timezone.utc) + timedelta(
            days=SETUP_CODE_DAYS
        )
    try:
        rows = await repo_query(
            "CREATE user CONTENT $data RETURN AFTER", {"data": data}
        )
    except Exception as e:
        if "already contains" in str(e).lower() or "unique" in str(e).lower():
            raise ConflictError("That username is taken.") from e
        raise
    user = user_from_row(rows[0])
    logger.info(f"User {user.username} was created with role {user.role}.")
    return user, code


async def update_user(
    user_id: str,
    *,
    display_name: Optional[str] = None,
    email: Optional[str] = None,
    role: Optional[str] = None,
    disabled: Optional[bool] = None,
    username: Optional[str] = None,
    clear_email: bool = False,
) -> User:
    """Change a user's details. Keeps at least one enabled admin."""
    from api.auth_login import clean_username

    user = await require_user(user_id)
    changes: Dict[str, Any] = {}
    if username is not None:
        name = clean_username(username)
        other = await find_by_username(name)
        if other is not None and other.id != user.id:
            raise ConflictError("That username is taken.")
        changes["username"] = name
        changes["username_key"] = username_key(name)
    if display_name is not None:
        changes["display_name"] = clean_display_name(display_name) or user.username
    if email is not None or clear_email:
        mail = None if clear_email else clean_email(email)
        changes["email"] = mail
    if role is not None:
        changes["role"] = clean_role(role)
    if disabled is not None:
        changes["disabled"] = bool(disabled)

    losing_admin = (
        user.role == ROLE_ADMIN
        and not user.disabled
        and (
            changes.get("role", ROLE_ADMIN) != ROLE_ADMIN
            or changes.get("disabled") is True
        )
    )
    if losing_admin and len(await enabled_admin_ids()) <= 1:
        raise ConflictError("There must be at least one admin who can sign in.")
    if not changes:
        return user

    sets = ", ".join(
        f"{key} = ${key}" if value is not None else f"{key} = NONE"
        for key, value in changes.items()
    )
    params = {k: v for k, v in changes.items() if v is not None}
    params["id"] = _user_record(user.id)
    rows = await repo_query(
        f"UPDATE $id SET {sets}, updated = time::now() RETURN AFTER", params
    )
    forget_cached_user(user.id)
    if changes.get("disabled") is True:
        from api import auth_sessions

        await auth_sessions.revoke_user_sessions(user.id)
    return user_from_row(rows[0])


async def set_password(user_id: str, password: str) -> None:
    """Set a new password; every session of the user ends."""
    from api import auth_sessions
    from api.auth_login import check_new_password, hash_password

    user = await require_user(user_id)
    secret = check_new_password(password, user.username)
    password_hash = await asyncio.to_thread(hash_password, secret)
    await repo_query(
        "UPDATE $id SET password_hash = $hash, setup_code_hash = NONE, "
        "setup_code_expires = NONE, updated = time::now()",
        {"id": _user_record(user.id), "hash": password_hash},
    )
    forget_cached_user(user.id)
    await auth_sessions.revoke_user_sessions(user.id)
    # A sign-in that got as far as the old password ends too (ADR-026).
    await repo_query(
        "DELETE auth_challenge WHERE user = $id RETURN NONE",
        {"id": _user_record(user.id)},
    )


async def issue_setup_code(user_id: str, reset_password: bool = True) -> str:
    """
    A new one-time setup code for a user (an invitation, or a reset of a
    forgotten password). A reset removes the old password and signs the user
    out everywhere: whoever had it cannot use it any more.
    """
    from api import auth_sessions

    user = await require_user(user_id)
    code = new_setup_code()
    extra = ", password_hash = NONE" if reset_password else ""
    await repo_query(
        f"UPDATE $id SET setup_code_hash = $hash, setup_code_expires = $expires{extra}, "
        "updated = time::now()",
        {
            "id": _user_record(user.id),
            "hash": _hash_code(code),
            "expires": datetime.now(timezone.utc) + timedelta(days=SETUP_CODE_DAYS),
        },
    )
    forget_cached_user(user.id)
    if reset_password:
        await auth_sessions.revoke_user_sessions(user.id)
    return code


async def redeem_setup_code(username: str, code: str, password: str) -> User:
    """Set the password of the user the setup code was made for."""
    user = await find_by_username(username)
    expected = (user.setup_code_hash if user else None) or "0" * 64
    matches = hmac.compare_digest(_hash_code(code).encode(), expected.encode())
    if user is None or not matches or not user.setup_pending:
        raise AuthenticationError("The username or the setup code is not correct.")
    if user.disabled:
        raise AuthenticationError("This account is disabled.")
    await set_password(user.id, password)
    return await require_user(user.id)


async def record_login(user_id: str) -> None:
    try:
        await repo_query(
            "UPDATE $id SET last_login = time::now() RETURN NONE",
            {"id": _user_record(user_id)},
        )
    except Exception as e:
        logger.warning(f"Could not record the sign-in time: {e}")


async def assign_unowned_to(user_id: str) -> None:
    """Give notebooks, sources, notes and chats without an owner to this user."""
    owner = _user_record(user_id)
    for table in ("notebook", "source", "note", "chat_session"):
        await repo_query(
            f"UPDATE {table} SET owner = $owner WHERE owner = NONE RETURN NONE",
            {"owner": owner},
        )


async def delete_user(user_id: str, reassign_to: str) -> None:
    """
    Delete a user. Their notebooks, sources, notes and chats go to
    ``reassign_to``; their shares, sessions, passkeys and access keys go away
    (database events of migrations 43 and 44).
    """
    user = await require_user(user_id)
    heir = await require_user(reassign_to)
    if heir.id == user.id:
        raise InvalidInputError("Choose another user to take over the notebooks.")
    if user.role == ROLE_ADMIN and not user.disabled:
        if len(await enabled_admin_ids()) <= 1:
            raise ConflictError("There must be at least one admin who can sign in.")
    old, new = _user_record(user.id), _user_record(heir.id)
    for table in ("notebook", "source", "note", "chat_session"):
        await repo_query(
            f"UPDATE {table} SET owner = $new WHERE owner = $old RETURN NONE",
            {"old": old, "new": new},
        )
    # A share the heir had on a notebook they now own is pointless.
    await repo_query(
        "DELETE notebook_share WHERE user = $new AND notebook.owner = $new RETURN NONE",
        {"new": new},
    )
    await repo_query("DELETE $id", {"id": old})
    from api import auth_sessions

    auth_sessions.clear_session_cache()
    forget_cached_user(user.id)
    logger.info(f"User {user.username} was deleted.")
