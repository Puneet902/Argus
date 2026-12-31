"""Sliding-window per-agent rate limiter."""

from __future__ import annotations

import threading
import time
from collections import deque

from contracts.errors import RateLimitError


class SlidingWindowRateLimiter:
    """Thread-safe per-key sliding-window rate limiter."""

    def __init__(self, *, max_requests: int = 120, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check(self, key: str, *, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        cutoff = ts - self.window_seconds
        with self._lock:
            dq = self._buckets.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= self.max_requests:
                retry_after = max(0.01, (dq[0] + self.window_seconds) - ts)
                raise RateLimitError(
                    f"Rate limit exceeded for {key} ({self.max_requests}/{self.window_seconds}s)",
                    retry_after_seconds=round(retry_after, 3),
                )
            dq.append(ts)
