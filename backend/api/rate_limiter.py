"""In-memory sliding-window limits (FR-VT-4), per instance, and the address they count.

Figure 4.1: the API layer limits, before the service is called.
"""

import threading
import time
from collections import defaultdict, deque

from fastapi import Request


class RateLimiter:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float) -> int | None:
        """Records one request; returns seconds to wait when over the limit."""
        now = self._clock()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return max(1, int(hits[0] + window - now) + 1)
            hits.append(now)
            return None


def client_ip(request: Request) -> str:
    """The address the rate limits count (FR-VT-4): the last entry of X-Forwarded-For, which
    Cloud Run appends after whatever the caller sent, so a forged header changes nothing (4.3.3);
    without the header, the peer."""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.rsplit(",", 1)[-1].strip()
    return request.client.host if request.client else ""
