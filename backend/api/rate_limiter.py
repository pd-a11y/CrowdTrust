"""RateLimiter (figure 4.4, the API layer of figure 4.1): the limits of 4.1.7, counted before the
service is called, and the address they count.

Two layers (4.1.7): the instance's memory first holds back a key this instance saw refused, until
its window ends, without reading the database; every other request is counted in the store
(`Store.hit`, one transaction on `rate_limits/{key}`: one read and one write), so the limits hold
across instances and a flood held back in memory costs no reads or writes.
"""

import math
import threading
from collections.abc import Callable
from datetime import datetime

from fastapi import Request

from ..adapters.store import Refused, Store

# Above this many held keys, the ones whose window has ended are dropped.
HELD_KEYS = 10_000


class RateLimiter:
    def __init__(self, store: Store, clock: Callable[[], datetime]):
        self._store = store
        self._clock = clock
        self._held: dict[str, tuple[datetime, str]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, per_minute: int, per_day: int | None) -> Refused | None:
        """Counts one request under `key`; None when it may go on, else the refusal with the
        window and the seconds until it ends."""
        now = self._clock()
        with self._lock:
            held = self._held.get(key)
        if held is not None and now < held[0]:
            until, window = held
            return Refused(window, max(1, math.ceil((until - now).total_seconds())), until)
        refused = self._store.hit(key, per_minute, per_day, now)
        if refused is not None:
            with self._lock:
                if len(self._held) >= HELD_KEYS:
                    self._held = {k: v for k, v in self._held.items() if v[0] > now}
                self._held[key] = (refused.until, refused.window)
        return refused


def client_ip(request: Request) -> str:
    """The address the rate limits count (FR-VT-4): the last entry of X-Forwarded-For, which
    Cloud Run appends after whatever the caller sent, so a forged header changes nothing (4.3.3);
    without the header, the peer."""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.rsplit(",", 1)[-1].strip()
    return request.client.host if request.client else ""
