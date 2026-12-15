"""
Brute-force protection for password checks.

Counts failed password attempts per client address. After
``OPEN_NOTEBOOK_LOGIN_MAX_ATTEMPTS`` failures (default 5) the address is locked
out for ``OPEN_NOTEBOOK_LOGIN_LOCKOUT_SECONDS`` (default 30); every failure
after that doubles the lockout, up to 15 minutes. A successful login clears
the count.

The count is kept in memory and written through to the database
(``auth_lockout``, migration 45; the record id is a SHA-256 of the address),
so a restart does not reset a lockout and several API processes share it.
Use the async methods (``check``, ``failure``, ``success``); they read the
stored count before deciding. When the database cannot be reached the
in-memory count still applies: the throttle never gets weaker than before.

Client address: ``request.client.host``. uvicorn fills it from
``X-Forwarded-For`` for requests from 127.0.0.1 (its default
``forwarded_allow_ips``), which is how the bundled Next.js proxy reaches the
API, and that proxy passes the header on. So behind a reverse proxy that
overwrites the header (Caddy does for untrusted clients) the count is per real
device; a proxy that passes on a client's own header would let that client
pick its address. Set ``OPEN_NOTEBOOK_TRUST_FORWARDED_FOR=true`` only when a
reverse proxy you control on another address sets ``X-Forwarded-For`` (the
right-most entry is used); otherwise a client could dodge the lockout by
sending a different header each time.
"""

import hashlib
import os
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional

from fastapi import Request
from loguru import logger

DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_LOCKOUT_SECONDS = 30
MAX_LOCKOUT_SECONDS = 15 * 60
# A failure streak older than this is forgotten.
FAILURE_WINDOW_SECONDS = 15 * 60
# Upper bound on tracked addresses, so a flood of distinct sources cannot grow
# the table without limit.
MAX_TRACKED_CLIENTS = 10_000

_TRUE_VALUES = {"1", "true", "yes", "on"}


def _positive_int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning(f"Invalid {name}={raw!r}; using the default of {default}")
        return default
    return value if value > 0 else default


@dataclass
class _ClientState:
    failures: int = 0
    lockouts: int = 0
    locked_until: float = 0.0
    last_failure: float = 0.0


class LoginRateLimiter:
    """Per-client failed-attempt counter with a growing temporary lockout."""

    def __init__(
        self,
        max_attempts: Optional[int] = None,
        lockout_seconds: Optional[int] = None,
        max_lockout_seconds: int = MAX_LOCKOUT_SECONDS,
        window_seconds: int = FAILURE_WINDOW_SECONDS,
        clock: Callable[[], float] = time.time,
        persist: bool = False,
    ) -> None:
        self.max_attempts = max_attempts or _positive_int_env(
            "OPEN_NOTEBOOK_LOGIN_MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS
        )
        self.lockout_seconds = lockout_seconds or _positive_int_env(
            "OPEN_NOTEBOOK_LOGIN_LOCKOUT_SECONDS", DEFAULT_LOCKOUT_SECONDS
        )
        self.max_lockout_seconds = max(max_lockout_seconds, self.lockout_seconds)
        self.window_seconds = window_seconds
        self._clock = clock
        self._clients: Dict[str, _ClientState] = {}
        # Write through to the database (wall-clock times, so they survive a
        # restart). Off for limiters made in tests and when no table exists.
        self.persist = persist

    def retry_after(self, key: str) -> int:
        """Seconds left on the lockout for ``key``; 0 when it may try again."""
        state = self._clients.get(key)
        if state is None:
            return 0
        remaining = state.locked_until - self._clock()
        if remaining <= 0:
            return 0
        return max(1, int(remaining + 0.999))

    def record_failure(self, key: str) -> int:
        """
        Count a failed attempt. Returns the lockout it started, in seconds, or
        0 while the client is still under the limit.
        """
        now = self._clock()
        state = self._clients.get(key)
        if state is None or now - state.last_failure > self.window_seconds:
            self._prune(now)
            state = _ClientState()
            self._clients[key] = state

        state.failures += 1
        state.last_failure = now
        if state.failures < self.max_attempts:
            return 0

        state.lockouts += 1
        lockout = min(
            self.lockout_seconds * (2 ** (state.lockouts - 1)),
            self.max_lockout_seconds,
        )
        state.locked_until = now + lockout
        logger.warning(
            f"Login locked for {lockout}s after {state.failures} failed attempts "
            f"from {key}"
        )
        return int(lockout)

    def record_success(self, key: str) -> None:
        """Forget the failures of a client that just authenticated."""
        self._clients.pop(key, None)

    def reset(self) -> None:
        """Forget everything in memory (tests)."""
        self._clients.clear()

    # --- persistent: what the routers and the middleware use -------------------

    @staticmethod
    def _record_key(key: str) -> str:
        return hashlib.sha256(("lockout\x00" + key).encode("utf-8")).hexdigest()

    async def _load(self, key: str) -> None:
        if not self.persist:
            return
        from open_notebook.database.repository import repo_query

        try:
            rows = await repo_query(
                "SELECT * FROM type::thing('auth_lockout', $id)",
                {"id": self._record_key(key)},
            )
        except Exception as e:
            logger.warning(f"Could not read the sign-in lockout: {e}")
            return
        row = rows[0] if rows and isinstance(rows[0], dict) else None
        if row is None:
            return
        stored = _ClientState(
            failures=int(row.get("failures") or 0),
            lockouts=int(row.get("lockouts") or 0),
            locked_until=float(row.get("locked_until") or 0.0),
            last_failure=float(row.get("last_failure") or 0.0),
        )
        current = self._clients.get(key)
        if current is None or stored.last_failure > current.last_failure:
            self._clients[key] = stored

    async def _save(self, key: str) -> None:
        if not self.persist:
            return
        from open_notebook.database.repository import repo_query

        state = self._clients.get(key)
        try:
            if state is None:
                await repo_query(
                    "DELETE type::thing('auth_lockout', $id) RETURN NONE",
                    {"id": self._record_key(key)},
                )
            else:
                await repo_query(
                    "UPSERT type::thing('auth_lockout', $id) SET failures = $failures, "
                    "lockouts = $lockouts, locked_until = $locked_until, "
                    "last_failure = $last_failure RETURN NONE",
                    {
                        "id": self._record_key(key),
                        "failures": state.failures,
                        "lockouts": state.lockouts,
                        "locked_until": float(state.locked_until),
                        "last_failure": float(state.last_failure),
                    },
                )
                if self._clock() - getattr(self, "_last_purge", 0.0) > 3600:
                    self._last_purge = self._clock()
                    await repo_query(
                        "DELETE auth_lockout WHERE locked_until < $now AND "
                        "last_failure < $stale RETURN NONE",
                        {
                            "now": float(self._clock()),
                            "stale": float(self._clock() - self.window_seconds),
                        },
                    )
        except Exception as e:
            logger.warning(f"Could not store the sign-in lockout: {e}")

    async def check(self, key: str) -> int:
        """Seconds left on the lockout for ``key`` (stored count included)."""
        await self._load(key)
        return self.retry_after(key)

    async def failure(self, key: str) -> int:
        """Count a failed attempt and store it. Returns a lockout it started."""
        await self._load(key)
        lockout = self.record_failure(key)
        await self._save(key)
        return lockout

    async def success(self, key: str) -> None:
        """Forget the failures of ``key``, here and in the database."""
        had = key in self._clients
        self.record_success(key)
        if had or self.persist:
            await self._save(key)

    def _prune(self, now: float) -> None:
        if len(self._clients) < MAX_TRACKED_CLIENTS:
            return
        stale = [
            key
            for key, state in self._clients.items()
            if state.locked_until <= now
            and now - state.last_failure > self.window_seconds
        ]
        for key in stale:
            del self._clients[key]
        if len(self._clients) >= MAX_TRACKED_CLIENTS:
            # Still full of live entries: drop the oldest streaks first.
            oldest = sorted(self._clients.items(), key=lambda kv: kv[1].last_failure)
            for key, _ in oldest[: MAX_TRACKED_CLIENTS // 10]:
                del self._clients[key]


def client_key(request: Request) -> str:
    """The address failed attempts are counted against (see module docstring)."""
    peer = request.client.host if request.client else "unknown"
    trust = (os.environ.get("OPEN_NOTEBOOK_TRUST_FORWARDED_FOR") or "").strip().lower()
    if trust in _TRUE_VALUES:
        forwarded = request.headers.get("x-forwarded-for", "")
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        if hops:
            return hops[-1]
    return peer


# Shared by POST /api/auth/login and the deprecated password-bearer path, so
# guesses through either one count against the same budget.
login_rate_limiter = LoginRateLimiter(persist=True)
