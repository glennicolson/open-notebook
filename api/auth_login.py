"""
The instance's login, and where it comes from (ADR-025).

There is one shared login. It can be configured in two places:

- **the database** (``auth_login:main``, migration 41): a username and a salted
  scrypt hash of the password, created from the setup form or with
  ``uv run python scripts/login.py set``. The password is never stored and cannot be read
  back from the database, a backup or a file. This is the normal way.
- **the environment** (``OPEN_NOTEBOOK_PASSWORD``, optionally with
  ``OPEN_NOTEBOOK_USERNAME``): plain text in a file or a Docker secret. Kept
  for unattended installs. While it is set it is the login in force and the
  one in the database is ignored.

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
from typing import AsyncIterator, Optional

from loguru import logger

from api import auth_sessions
from api.auth_sessions import (
    configured_username,
    session_secret,
    username_matches,
)
from open_notebook.config import DATA_FOLDER
from open_notebook.database.repository import repo_query
from open_notebook.exceptions import (
    AuthenticationError,
    ConflictError,
    InvalidInputError,
)
from open_notebook.utils.encryption import get_secret_from_env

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


@dataclass(frozen=True)
class LoginConfig:
    """The login the API enforces right now."""

    source: str = SOURCE_NONE
    username: Optional[str] = None
    # Set only for the environment login (the configured plain text).
    password: Optional[str] = None
    # Set only for the database login.
    password_hash: Optional[str] = None
    # Key the session tokens are hashed with (api.auth_sessions).
    session_secret: str = ""
    # The database login has passkeys: the password alone does not sign in
    # (api.auth_passkeys, ADR-026).
    second_step: bool = False

    @property
    def enabled(self) -> bool:
        return self.source != SOURCE_NONE

    @property
    def username_required(self) -> bool:
        return self.enabled and self.username is not None

    @property
    def password_bearer_possible(self) -> bool:
        """Whether the raw password could be a bearer token at all: only the
        environment login without a username has one to compare with."""
        return self.source == SOURCE_ENVIRONMENT and self.username is None


@dataclass(frozen=True)
class StoredLogin:
    username: str
    password_hash: str
    # How many passkeys are registered. Above zero, signing in takes a second
    # step. Read with the login so both are cached, and held, together.
    passkeys: int = 0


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
    """Read the login record. Raises what the database raises."""
    rows = await repo_query(
        "SELECT username, password_hash FROM type::thing('auth_login', 'main')"
    )
    row = rows[0] if rows else None
    if not isinstance(row, dict):
        return None
    username, password_hash = row.get("username"), row.get("password_hash")
    if not isinstance(username, str) or not isinstance(password_hash, str):
        return None
    if not username or not password_hash:
        return None
    counted = await repo_query("SELECT count() AS n FROM auth_passkey GROUP ALL")
    first = counted[0] if counted else None
    passkeys = first.get("n", 0) if isinstance(first, dict) else 0
    return StoredLogin(
        username=username,
        password_hash=password_hash,
        passkeys=passkeys if isinstance(passkeys, int) else 0,
    )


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


def _database_session_secret(stored: StoredLogin) -> str:
    # The hash changes with every new password (fresh salt) and the username
    # is part of the key, so changing either signs every session out. Knowing
    # this key does not help anyone sign in: a session is found by the hash of
    # a 256-bit random token that only the browser holds.
    return "database\x00" + session_secret(stored.password_hash, stored.username)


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
        username=stored.username,
        password_hash=stored.password_hash,
        session_secret=_database_session_secret(stored),
        second_step=stored.passkeys > 0,
    )


@asynccontextmanager
async def hold_login() -> AsyncIterator[None]:
    """
    Keep enforcing the login in force while the database is replaced.

    A restore empties the database and imports the backup. For those seconds
    the login record is gone, which would read as "no login" and open the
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
    Whether ``username`` and ``password`` are the configured login.

    Both halves are always checked, in constant time for what is compared and
    with the slow hash always computed, so neither the answer nor the time it
    takes says which half was wrong.
    """
    if config.source == SOURCE_ENVIRONMENT:
        password_ok = hmac.compare_digest(
            password.encode("utf-8"), (config.password or "").encode("utf-8")
        )
    elif config.source == SOURCE_DATABASE:
        # Off the event loop: a tenth of a second of CPU and 64 MiB.
        password_ok = await asyncio.to_thread(
            verify_password, password, config.password_hash or ""
        )
    else:
        return False
    username_ok = config.username is None or username_matches(username, config.username)
    return password_ok and username_ok


# --- changing the stored login ---------------------------------------------------


async def _forget_sessions() -> None:
    """
    Sign everyone out: the old sessions could not be validated any more. A
    sign-in that had only got as far as the password ends with them (ADR-026).
    """
    await repo_query("DELETE auth_session")
    await repo_query("DELETE auth_challenge RETURN NONE")
    auth_sessions.clear_session_cache()


async def create_login(username: str, password: str) -> StoredLogin:
    """Create the login. Fails with ``ConflictError`` when one already exists."""
    name = clean_username(username)
    secret = check_new_password(password, name)
    if await load_stored_login() is not None:
        raise ConflictError("A login already exists.")
    password_hash = await asyncio.to_thread(hash_password, secret)
    try:
        # CREATE on a fixed record id fails when it exists, so two people
        # submitting the setup form at once cannot both win.
        await repo_query(
            "CREATE type::thing('auth_login', 'main') "
            "SET username = $username, password_hash = $password_hash",
            {"username": name, "password_hash": password_hash},
        )
    except Exception as e:
        if "already exists" in str(e).lower():
            raise ConflictError("A login already exists.") from e
        raise
    invalidate_login_cache()
    clear_setup_code()
    await _forget_sessions()
    logger.info("The login was created and is now required.")
    return StoredLogin(username=name, password_hash=password_hash)


async def set_login(username: str, password: str) -> StoredLogin:
    """Create or replace the login without the current password (the terminal
    command: whoever can run it already has the database)."""
    name = clean_username(username)
    secret = check_new_password(password, name)
    password_hash = await asyncio.to_thread(hash_password, secret)
    await repo_query(
        "UPSERT type::thing('auth_login', 'main') SET username = $username, "
        "password_hash = $password_hash, updated = time::now()",
        {"username": name, "password_hash": password_hash},
    )
    invalidate_login_cache()
    clear_setup_code()
    await _forget_sessions()
    return StoredLogin(username=name, password_hash=password_hash)


async def change_login(
    current_password: str,
    new_username: Optional[str] = None,
    new_password: Optional[str] = None,
) -> StoredLogin:
    """
    Change the username, the password or both. The current password is asked
    for again, so a browser left signed in cannot be used to take the login.
    """
    stored = await load_stored_login()
    if stored is None:
        raise InvalidInputError("There is no stored login to change.")
    if not await asyncio.to_thread(
        verify_password, current_password, stored.password_hash
    ):
        raise AuthenticationError("The current password is not correct.")

    name = clean_username(new_username) if new_username else stored.username
    if new_password:
        secret = check_new_password(new_password, name)
        password_hash = await asyncio.to_thread(hash_password, secret)
    else:
        if username_matches(current_password, name):
            raise InvalidInputError("The password must differ from the username.")
        password_hash = stored.password_hash
    if name == stored.username and password_hash == stored.password_hash:
        raise InvalidInputError("Nothing to change.")

    await repo_query(
        "UPDATE type::thing('auth_login', 'main') SET username = $username, "
        "password_hash = $password_hash, updated = time::now()",
        {"username": name, "password_hash": password_hash},
    )
    invalidate_login_cache()
    await _forget_sessions()
    logger.info("The login was changed; every session was signed out.")
    return StoredLogin(
        username=name, password_hash=password_hash, passkeys=stored.passkeys
    )


async def remove_login() -> bool:
    """Delete the stored login. True when there was one."""
    existed = await load_stored_login() is not None
    await repo_query("DELETE type::thing('auth_login', 'main')")
    # The second step belongs to the login: without one there is nothing for
    # a passkey or a recovery code to be the second step of.
    for table in ("auth_passkey", "auth_recovery_code", "auth_challenge"):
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
