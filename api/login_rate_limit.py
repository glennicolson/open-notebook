"""
Brute-force protection for password checks.

Counts failed password attempts per client address. After
``OPEN_NOTEBOOK_LOGIN_MAX_ATTEMPTS`` failures (default 5) the address is locked
out for ``OPEN_NOTEBOOK_LOGIN_LOCKOUT_SECONDS`` (default 30); every failure
after that doubles the lockout, up to 15 minutes. A successful login clears
the count.

The state is in memory, per API process: a restart forgets it, which is fine
for a throttle (it only ever makes guessing slower, never grants access).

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
        clock: Callable[[], float] = time.monotonic,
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
        """Forget everything (tests)."""
        self._clients.clear()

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
login_rate_limiter = LoginRateLimiter()
