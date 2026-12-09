"""In-memory sliding-window rate limit for ordinary API calls.

Correct because tutor-api runs exactly one process. Login/register throttling uses the
auth_attempts table instead so it survives restarts."""

import time
from collections import defaultdict, deque

from tutor.errors import ApiError


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window_s: float) -> None:
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > window_s:
            q.popleft()
        if len(q) >= limit:
            retry = int(window_s - (now - q[0])) + 1
            raise ApiError(429, "rate_limited", "Too many requests", headers={"Retry-After": str(retry)})
        q.append(now)

    def reset(self) -> None:
        self._hits.clear()


limiter = RateLimiter()
