"""What 4.2.5 counts from the logs: degraded and failed checks, failed external calls, and what one
request did.

Each event is one JSON log line, so Cloud Logging can make a metric of it, and a counter in the
process, so tests can read it back. A line never carries an IP address, an email or a post's text.

The request line (`api/routes.py`) also carries, by 4.2.5 and C.8, the post id of a check and the
duration and error class of each external call. Those come from deep inside the service and the
pipeline, so they are gathered in one `RequestRecord` per request, held in a context variable: the
API layer opens it before the route runs and writes it into the line afterwards, and any layer can
add to it with `set_post_id` and `record_call` without being handed anything. Outside a request (a
script, a test that calls the service directly) both do nothing.
"""

import json
import logging
import threading
import time
from collections import Counter
from contextvars import ContextVar, Token

log = logging.getLogger("crowdtrust")


class Metrics:
    def __init__(self):
        self._lock = threading.Lock()
        self.counts: Counter[str] = Counter()

    def event(self, name: str, **fields) -> None:
        with self._lock:
            self.counts[name] += 1
            if "kind" in fields:
                self.counts[f"{name}:{fields['kind']}"] += 1
        log.info(json.dumps({"event": name, **fields}, sort_keys=True))

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self.counts)


class RequestRecord:
    """What one request's log line gathers while the request runs (4.2.5): the post id of a check,
    and per external dependency the number of calls, their total duration and the failed ones by
    error class. One item per dependency keeps a job's line short, though it makes up to 200
    lookups; a public request calls each dependency at most once, so its item is that one call."""

    def __init__(self):
        self.post_id: str | None = None
        self._calls: dict[str, dict] = {}
        self._lock = threading.Lock()

    def add_call(self, dependency: str, ms: int, error: str | None = None) -> None:
        with self._lock:
            item = self._calls.setdefault(dependency, {"dependency": dependency, "n": 0, "ms": 0})
            item["n"] += 1
            item["ms"] += ms
            if error is not None:
                errors = item.setdefault("errors", {})
                errors[error] = errors.get(error, 0) + 1

    def calls(self) -> list[dict]:
        """The items in the order the dependencies were first called."""
        with self._lock:
            return [dict(item) for item in self._calls.values()]


_current: ContextVar[RequestRecord | None] = ContextVar("crowdtrust_request", default=None)


def start_request() -> tuple[RequestRecord, Token]:
    """Opens the record of a request; the token closes it again (`end_request`)."""
    record = RequestRecord()
    return record, _current.set(record)


def end_request(token: Token) -> None:
    _current.reset(token)


def set_post_id(post_id: str) -> None:
    """The post id a check runs under (4.2.5: the path does not carry it)."""
    record = _current.get()
    if record is not None:
        record.post_id = post_id


def record_call(dependency: str, started: float, error: str | None = None) -> None:
    """One call to an external dependency that began at `started` (time.monotonic) and has just
    ended, or whose wait has just ended: for a call that timed out, the duration is the time
    waited. `error` is its error class, None when it answered. It is recorded by the thread that
    waited for the call, so nothing has to be carried into a worker thread."""
    record = _current.get()
    if record is not None:
        record.add_call(dependency, round((time.monotonic() - started) * 1000), error)
