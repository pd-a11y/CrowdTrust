"""What 4.2.5 counts from the logs: degraded checks, late and missing explanations, failed external
calls.

Each event is one JSON log line, so Cloud Logging can make a metric of it, and a counter in the
process, so tests
can read it back. A line never carries an IP address, an email or a post's text.
"""

import json
import logging
import threading
from collections import Counter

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
