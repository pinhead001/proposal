"""In-process rate limit for the routes that call the LLM.

Every generation request spends API credit, so this caps how many can start per
minute across the whole deployment. It lives in memory, which is correct only
because the app runs a single worker (see the Dockerfile).
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable

from fastapi import HTTPException

from app.core.config import GENERATION_RATE_LIMIT_PER_MINUTE

RATE_LIMIT_WINDOW_SECONDS = 60.0


class SlidingWindowLimiter:
    """Allow at most `limit` events in any `window_seconds` span. A limit of 0 disables it."""

    def __init__(self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._clock = clock
        self._events: deque[float] = deque()
        self._lock = threading.Lock()

    def try_acquire(self) -> float | None:
        """Record an event and return None, or return the seconds to wait if the limit is reached."""
        if self.limit <= 0:
            return None
        with self._lock:
            now = self._clock()
            while self._events and now - self._events[0] >= self.window_seconds:
                self._events.popleft()
            if len(self._events) >= self.limit:
                return self.window_seconds - (now - self._events[0])
            self._events.append(now)
            return None

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


generation_limiter = SlidingWindowLimiter(GENERATION_RATE_LIMIT_PER_MINUTE, RATE_LIMIT_WINDOW_SECONDS)


def enforce_generation_rate_limit() -> None:
    retry_after = generation_limiter.try_acquire()
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many generation requests. Wait a minute and try again.",
            headers={"Retry-After": str(math.ceil(retry_after))},
        )
