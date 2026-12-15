"""
The instance's login, and where it comes from (ADR-025, ADR-028).

Signing in can be configured in two places:

- **the database**: user accounts (``user``, migration 43; api/users.py), each
  with a username and a salted scrypt hash of the password. The first one, an
  admin, is created from the setup form or with
  ``uv run python scripts/login.py set``; admins add the others. Passwords are
  never stored and cannot be read back from the database, a backup or a file.
  This is the normal way.
- **the environment** (``OPEN_NOTEBOOK_PASSWORD``, optionally with
  ``OPEN_NOTEBOOK_USERNAME``): plain text in a file or a Docker secret. Kept
  for unattended installs: one admin, no other accounts. While it is set it is
  the login in force and the accounts in the database are ignored.

With neither, authentication is off.

``get_login_config()`` is what the middleware and the auth router ask on every
request. The database answer is cached for a few seconds; creating, changing
or removing the login clears the cache in the process that did it, and other
API processes follow within ``LOGIN_CACHE_SECONDS``.
"""

import asyncio
import base64
import hashlib
import hmac
import os
import secrets
import time
import unicodedata
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, AsyncIterator, Optional

from loguru import logger

from api import auth_sessions
from api.auth_sessions import (
    configured_username,
    session_secret,
    username_matches,
)
from api.principal import ROLE_ADMIN
from open_notebook.config import DATA_FOLDER
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    AuthenticationError,
    ConflictError,
    InvalidInputError,
)
from open_notebook.utils.encryption import get_secret_from_env

if TYPE_CHECKING:
    from api.users import User

SOURCE_NONE = "none"
SOURCE_ENVIRONMENT = "environment"
SOURCE_DATABASE = "database"

# How long the database answer is trusted without asking again. Also the upper
# bound on how long a change made by another process (a second API worker, or
# the terminal command) takes to reach this one.
LOGIN_CACHE_SECONDS = 15.0

MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 256
MAX_USERNAME_LENGTH = 64

# scrypt, from the standard library. N=2^16, r=8, p=1 needs 64 MiB and about a
# tenth of a second per guess on current hardware. The parameters are stored
# with each hash, so they can be raised later without breaking old ones.
_SCRYPT_N = 2**16
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SCRYPT_SALT_BYTES = 16
_SCRYPT_MAXMEM = 2**28
# Upper bounds accepted when reading a stored hash, so a tampered record
# cannot make every login attempt cost gigabytes.
_SCRYPT_MAX_N = 2**20
_SCRYPT_MAX_R = 16
_SCRYPT_MAX_P = 4

# --- password hashing ---------------------------------------------------------


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    return hashlib.scrypt(
        unicodedata.normalize("NFKC", password).encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=dklen,
        maxmem=_SCRYPT_MAXMEM,
    )


def hash_password(password: str) -> str:
    """``scrypt$N$r$p$salt$hash`` for ``password``, with a fresh random salt."""
    salt = secrets.token_bytes(_SCRYPT_SALT_BYTES)
    digest = _scrypt(password, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _SCRYPT_DKLEN)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    """Whether ``password`` matches a hash made by ``hash_password``."""
    try:
        scheme, n_raw, r_raw, p_raw, salt_raw, digest_raw = stored.split("$")
        n, r, p = int(n_raw), int(r_raw), int(p_raw)
        salt = base64.b64decode(salt_raw, validate=True)
        expected = base64.b64decode(digest_raw, validate=True)
    except (ValueError, TypeError):
        return False
    if scheme != "scrypt" or not expected:
        return False
    if not (
        1 < n <= _SCRYPT_MAX_N
        and n & (n - 1) == 0
        and 0 < r <= _SCRYPT_MAX_R
        and 0 < p <= _SCRYPT_MAX_P
    ):
        return False
    try:
        actual = _scrypt(password, salt, n, r, p, len(expected))
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(actual, expected)


# --- what a username and a password may be -------------------------------------


def clean_username(username: Optional[str]) -> str:
    value = unicodedata.normalize("NFKC", username or "").strip()
    if not value:
        raise InvalidInputError("Choose a username.")
    if len(value) > MAX_USERNAME_LENGTH:
        raise InvalidInputError(
            f"The username can be at most {MAX_USERNAME_LENGTH} characters."
        )
    if any(unicodedata.category(char).startswith("C") for char in value):
        raise InvalidInputError("The username contains a character that is not text.")
    return value


def check_new_password(password: Optional[str], username: str) -> str:
    value = password or ""
    if len(value) < MIN_PASSWORD_LENGTH:
        raise InvalidInputError(
            f"The password must be at least {MIN_PASSWORD_LENGTH} characters."
        )
    if len(value) > MAX_PASSWORD_LENGTH:
        raise InvalidInputError(
            f"The password can be at most {MAX_PASSWORD_LENGTH} characters."
        )
    if username_matches(value, username):
        raise InvalidInputError("The password must differ from the username.")
    return value


# --- the login in force ---------------------------------------------------------

# Sessions of database users are found by an HMAC of their token under this
# key. Nothing secret: the token is 256 random bits only the browser holds, so
# the stored hash does not help anyone sign in. What ends a user's sessions is
# deleting them (password change, disabling, sign out everywhere).
DATABASE_SESSION_SECRET = "database\x00users"


@dataclass(frozen=True)
class LoginConfig:
    """The login the API enforces right now."""

    source: str = SOURCE_NONE
    # Set only for the environment login.
    username: Optional[str] = None
    # Set only for the environment login (the configured plain text).
    password: Optional[str] = None
    # Key the session tokens are hashed with (api.auth_sessions).
    session_secret: str = ""
    # How many user accounts exist (database login).
    users: int = 0

    @property
    def enabled(self) -> bool:
        return self.source != SOURCE_NONE

    @property
    def username_required(self) -> bool:
        if self.source == SOURCE_DATABASE:
            return True
        return self.enabled and self.username is not None

    @property
    def password_bearer_possible(self) -> bool:
        """Whether the raw password could be a bearer token at all: only the
        environment login without a username has one to compare with."""
        return self.source == SOURCE_ENVIRONMENT and self.username is None


@dataclass(frozen=True)
class StoredLogin:
    """What the database says about sign-in: how many accounts there are."""

    users: int


_NOT_LOADED = object()
_cached_stored: object = _NOT_LOADED
_cached_at = 0.0


# Set while this process replaces the database (restore): see hold_login().
_held: Optional["LoginConfig"] = None


def invalidate_login_cache() -> None:
    """Forget the cached database login (after a change, and in tests)."""
    global _cached_stored, _cached_at
    _cached_stored = _NOT_LOADED
    _cached_at = 0.0


async def load_stored_login() -> Optional[StoredLogin]:
    """Whether user accounts exist. Raises what the database raises."""
    rows = await repo_query("SELECT count() AS n FROM user GROUP ALL")
    first = rows[0] if rows else None
    count = first.get("n", 0) if isinstance(first, dict) else 0
    if not isinstance(count, int) or count <= 0:
        return None
    return StoredLogin(users=count)


async def _stored_login(fresh: bool = False) -> Optional[StoredLogin]:
    global _cached_stored, _cached_at
    now = time.monotonic()
    if (
        not fresh
        and _cached_stored is not _NOT_LOADED
        and now - _cached_at < LOGIN_CACHE_SECONDS
    ):
        return _cached_stored  # type: ignore[return-value]
    stored = await load_stored_login()
    _cached_stored, _cached_at = stored, now
    return stored


def environment_login() -> Optional[LoginConfig]:
    password = get_secret_from_env("OPEN_NOTEBOOK_PASSWORD")
    if not password:
        return None
    username = configured_username()
    return LoginConfig(
        source=SOURCE_ENVIRONMENT,
        username=username,
        password=password,
        session_secret=session_secret(password, username),
    )


async def get_login_config(fresh: bool = False) -> LoginConfig:
    """
    The login in force. Raises when the database cannot say whether a login
    exists: the caller must refuse the request then, never let it through.
    """
    from_environment = environment_login()
    if from_environment is not None:
        return from_environment
    if _held is not None:
        return _held
    stored = await _stored_login(fresh=fresh)
    if stored is None:
        return LoginConfig()
    return LoginConfig(
        source=SOURCE_DATABASE,
        session_secret=DATABASE_SESSION_SECRET,
        users=stored.users,
    )


@asynccontextmanager
async def hold_login() -> AsyncIterator[None]:
    """
    Keep enforcing the login in force while the database is replaced.

    A restore empties the database and imports the backup. For those seconds
    the accounts are gone, which would read as "no login" and open the
    instance. Inside this block the answer is the one from before; afterwards
    the database is asked again.
    """
    global _held
    _held = await get_login_config(fresh=True)
    try:
        yield
    finally:
        _held = None
        invalidate_login_cache()


async def check_credentials(
    config: LoginConfig, username: Optional[str], password: str
) -> bool:
    """
    Whether ``username`` and ``password`` are the environment login.

    Both halves are always checked, in constant time for what is compared, so
    neither the answer nor the time it takes says which half was wrong. For
    accounts in the database use ``authenticate_user``.
    """
    if config.source != SOURCE_ENVIRONMENT:
        return False
    password_ok = hmac.compare_digest(
        password.encode("utf-8"), (config.password or "").encode("utf-8")
    )
    username_ok = config.username is None or username_matches(username, config.username)
    return password_ok and username_ok


_dummy_hash: Optional[str] = None


def _hash_to_compare_with_when_unknown() -> str:
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password(secrets.token_urlsafe(16))
    return _dummy_hash


async def authenticate_user(username: Optional[str], password: str) -> Optional["User"]:
    """
    The account ``username`` and ``password`` belong to, or None.

    The slow hash is computed whether or not the username exists, so the time
    an answer takes does not say which usernames are real. A disabled account
    is refused with ``AuthenticationError`` once the password was right.
    """
    from api import users

    user = await users.find_by_username(username)
    stored = (user.password_hash if user else None) or ""
    target = stored or await asyncio.to_thread(_hash_to_compare_with_when_unknown)
    ok = await asyncio.to_thread(verify_password, password, target)
    if user is None or not stored or not ok:
        return None
    if user.disabled:
        raise AuthenticationError("This account is disabled. Ask an admin.")
    return user


async def verify_user_password(user_id: str, password: str) -> bool:
    """Whether ``password`` is the current password of this user."""
    from api import users

    user = await users.get_user(user_id)
    if user is None or not user.password_hash:
        return False
    return await asyncio.to_thread(verify_password, password or "", user.password_hash)


# --- changing the stored login ---------------------------------------------------


async def _forget_sessions() -> None:
    """
    Sign everyone out. A sign-in that had only got as far as the password ends
    with them (ADR-026).
    """
    await repo_query("DELETE auth_session")
    await repo_query("DELETE auth_challenge RETURN NONE")
    auth_sessions.clear_session_cache()


async def create_login(username: str, password: str) -> "User":
    """
    Create the first account, an admin (the setup form). Fails with
    ``ConflictError`` when an account already exists. Notebooks made while
    there was no login become theirs.
    """
    from api import users

    name = clean_username(username)
    check_new_password(password, name)
    if await load_stored_login() is not None:
        raise ConflictError("A login already exists.")
    user, _ = await users.create_user(name, ROLE_ADMIN, password=password)
    await users.assign_unowned_to(user.id)
    invalidate_login_cache()
    clear_setup_code()
    await _forget_sessions()
    logger.info("The first account was created; signing in is now required.")
    return user


async def set_login(username: str, password: str) -> "User":
    """
    Create an admin account or reset one's password, without the current
    password (the terminal command: whoever can run it already has the
    database). An existing account of that name becomes an enabled admin.
    """
    from api import users

    name = clean_username(username)
    check_new_password(password, name)
    existing = await users.find_by_username(name)
    first = await load_stored_login() is None
    if existing is None:
        user, _ = await users.create_user(name, ROLE_ADMIN, password=password)
    else:
        await users.set_password(existing.id, password)
        await repo_query(
            "UPDATE $id SET role = 'admin', disabled = false, updated = time::now()",
            {"id": ensure_record_id(existing.id)},
        )
        users.forget_cached_user(existing.id)
        user = await users.require_user(existing.id)
    if first:
        await users.assign_unowned_to(user.id)
    invalidate_login_cache()
    clear_setup_code()
    await auth_sessions.revoke_user_sessions(user.id)
    return user


async def change_login(
    user_id: str,
    current_password: str,
    new_username: Optional[str] = None,
    new_password: Optional[str] = None,
) -> "User":
    """
    Change one's own username, password or both. The current password is
    asked for again, so a browser left signed in cannot be used to take the
    account. A new password signs the account out everywhere.
    """
    from api import users

    user = await users.require_user(user_id)
    if not user.password_hash:
        raise InvalidInputError("This account has no password yet.")
    if not await asyncio.to_thread(
        verify_password, current_password, user.password_hash
    ):
        raise AuthenticationError("The current password is not correct.")

    name = clean_username(new_username) if new_username else user.username
    if not new_password and username_matches(current_password, name):
        raise InvalidInputError("The password must differ from the username.")
    if name == user.username and not new_password:
        raise InvalidInputError("Nothing to change.")
    if name != user.username:
        await users.update_user(user.id, username=name)
    if new_password:
        await users.set_password(user.id, check_new_password(new_password, name))
    else:
        await auth_sessions.revoke_user_sessions(user.id)
    invalidate_login_cache()
    logger.info("An account changed its sign-in details; its sessions were ended.")
    return await users.require_user(user.id)


async def remove_login() -> bool:
    """
    Delete every account (the terminal command): signing in is off again.
    True when there was one. Notebooks are kept and belong to no one.
    """
    existed = await load_stored_login() is not None
    for table in ("notebook", "source", "note", "chat_session"):
        await repo_query(f"UPDATE {table} SET owner = NONE RETURN NONE")
    for table in (
        "notebook_share",
        "access_key",
        "auth_passkey",
        "auth_recovery_code",
        "auth_challenge",
        "user",
    ):
        await repo_query(f"DELETE {table} RETURN NONE")
    invalidate_login_cache()
    await _forget_sessions()
    return existed


# --- who may create the first login -----------------------------------------------
#
# Until a login exists the instance is open, and whoever creates the login
# takes the instance. "Only from this machine" cannot be told from the request:
# behind the bundled Next.js proxy, or any reverse proxy on the same host,
# every visitor arrives from 127.0.0.1, and the forwarding headers that would
# say otherwise are set by the client. So the setup form asks for something
# only a person with access to the server's files has: a one-time code the API
# writes into the data folder, readable by its owner only. The terminal
# command needs no code; running it is the same proof.

SETUP_CODE_FILENAME = "login-setup-code"


def setup_code_path() -> str:
    return os.path.abspath(os.path.join(DATA_FOLDER, SETUP_CODE_FILENAME))


def read_setup_code() -> Optional[str]:
    try:
        with open(setup_code_path(), "r", encoding="utf-8") as handle:
            return handle.read().strip() or None
    except OSError:
        return None


def ensure_setup_code() -> Optional[str]:
    """
    Make sure the setup code file exists and return its path, or None when it
    cannot be written (the terminal command still works then).
    """
    path = setup_code_path()
    if read_setup_code():
        return path
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            os.remove(path)  # an empty or unreadable leftover
        except FileNotFoundError:
            pass
        # O_EXCL: of two API processes starting together one writes the code
        # and the other reads it. Mode 600 from the first byte.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(secrets.token_urlsafe(18) + "\n")
    except FileExistsError:
        pass
    except OSError as e:
        logger.warning(f"Could not write the login setup code to {path}: {e}")
        return None
    return path


def clear_setup_code() -> None:
    try:
        os.remove(setup_code_path())
    except FileNotFoundError:
        pass
    except OSError as e:
        logger.warning(f"Could not remove the used login setup code: {e}")


def setup_code_matches(given: Optional[str]) -> bool:
    expected = read_setup_code()
    if not expected:
        return False
    return hmac.compare_digest(
        (given or "").strip().encode("utf-8"), expected.encode("utf-8")
    )
