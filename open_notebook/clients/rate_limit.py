"""A small in-memory sliding-window rate limiter.

Used by the chat widget (per widget and per visitor address). The state is per
process and forgotten on restart, like the login lockout: a throttle only ever
slows callers down, it never grants anything. The daily cap that must survive
restarts is kept in the database instead (``client_widget.usage_day_count``).
"""

import time
from collections import deque
from typing import Callable, Deque, Dict

MAX_TRACKED_KEYS = 10_000


class SlidingWindowLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._hits: Dict[str, Deque[float]] = {}

    def check(self, key: str, limit: int, window_seconds: float = 60.0) -> int:
        """Record a hit for `key`. Returns 0 when allowed, else seconds to wait."""
        now = self._clock()
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= MAX_TRACKED_KEYS:
                self._evict(now, window_seconds)
            hits = self._hits[key] = deque()
        while hits and now - hits[0] >= window_seconds:
            hits.popleft()
        if len(hits) >= max(1, limit):
            return max(1, int(window_seconds - (now - hits[0])) + 1)
        hits.append(now)
        return 0

    def _evict(self, now: float, window_seconds: float) -> None:
        stale = [
            k for k, v in self._hits.items() if not v or now - v[-1] >= window_seconds
        ]
        for key in stale:
            del self._hits[key]
        if len(self._hits) >= MAX_TRACKED_KEYS:
            # Everyone is active: drop the oldest half rather than grow forever.
            for key in list(self._hits)[: MAX_TRACKED_KEYS // 2]:
                del self._hits[key]

    def reset(self) -> None:
        self._hits.clear()
