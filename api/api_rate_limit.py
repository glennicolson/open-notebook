"""
A general request rate limit per caller (ADR-030).

Every request the auth middleware admits counts against its caller: the
session (one browser), the access key, or the environment login. Callers are
not limited while no login is configured (there is no caller to tell apart).

A token bucket per caller: ``OPEN_NOTEBOOK_API_RATE_LIMIT`` requests per minute
on average (default 600, ``0`` switches the limit off), with bursts of up to
``OPEN_NOTEBOOK_API_RATE_BURST`` (default 120) at once. The web UI fetches a
few dozen things per page, far below that; an agent looping on the API is
slowed down instead of taking the instance with it.

Read-only share links (api/routers/shared.py) have their own, lower limit per
client address: ``OPEN_NOTEBOOK_SHARE_RATE_LIMIT`` (default 60 per minute).

In memory, per API process: a restart forgets it, which is fine for a
throttle. The failed sign-in lockout is the one that persists
(api/login_rate_limit.py).
"""

import os
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional

from loguru import logger

from api.principal import KIND_OPEN, Principal

DEFAULT_PER_MINUTE = 600
DEFAULT_BURST = 120
DEFAULT_SHARE_PER_MINUTE = 60
MAX_TRACKED = 20_000


def _int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning(f"Invalid {name}={raw!r}; using the default of {default}")
        return default
    return max(0, value)


@dataclass
class _Bucket:
    tokens: float
    updated: float


class TokenBucketLimiter:
    """``per_minute`` on average, ``burst`` at once, per key. 0 = no limit."""

    def __init__(
        self,
        per_minute: int,
        burst: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.per_minute = per_minute
        self.burst = max(1, burst)
        self._clock = clock
        self._buckets: Dict[str, _Bucket] = {}

    def take(self, key: str) -> int:
        """Count one request. 0 when allowed, else seconds to wait."""
        if self.per_minute <= 0:
            return 0
        now = self._clock()
        rate = self.per_minute / 60.0
        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= MAX_TRACKED:
                self._buckets.clear()
            bucket = _Bucket(tokens=float(self.burst), updated=now)
            self._buckets[key] = bucket
        bucket.tokens = min(
            float(self.burst), bucket.tokens + (now - bucket.updated) * rate
        )
        bucket.updated = now
        if bucket.tokens >= 1.0:
            bucket.tokens -= 1.0
            return 0
        return max(1, int((1.0 - bucket.tokens) / rate + 0.999))

    def reset(self) -> None:
        self._buckets.clear()


def caller_key(principal: Principal) -> Optional[str]:
    """What a caller is counted as; None for no login (not limited)."""
    if principal.kind == KIND_OPEN:
        return None
    if principal.key_id:
        return f"key:{principal.key_id}"
    if principal.session_id:
        return f"session:{principal.session_id}"
    return f"{principal.kind}:{principal.user_id or ''}"


class ApiRateLimiter:
    def __init__(self) -> None:
        self.limiter = TokenBucketLimiter(
            _int_env("OPEN_NOTEBOOK_API_RATE_LIMIT", DEFAULT_PER_MINUTE),
            _int_env("OPEN_NOTEBOOK_API_RATE_BURST", DEFAULT_BURST),
        )

    def hit(self, principal: Principal) -> int:
        key = caller_key(principal)
        return self.limiter.take(key) if key else 0

    def reset(self) -> None:
        self.limiter.reset()


api_rate_limiter = ApiRateLimiter()

share_link_rate_limiter = TokenBucketLimiter(
    _int_env("OPEN_NOTEBOOK_SHARE_RATE_LIMIT", DEFAULT_SHARE_PER_MINUTE),
    max(1, _int_env("OPEN_NOTEBOOK_SHARE_RATE_LIMIT", DEFAULT_SHARE_PER_MINUTE) // 2),
)
