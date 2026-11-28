"""Log lines as JSON on stdout, one object a line, so Cloud Logging reads their fields (system
design 4.1.7, 4.2.5).

The request line in `api/routes.py` and the events in `metrics.py` are JSON already; the handler
lifts their fields into the record and adds `severity`, which Cloud Logging understands, and a plain
message becomes `{"severity": ..., "message": ...}`. Nothing personal is logged: no IP address,
email or post text. The service's own logger (`crowdtrust`) follows `LOG_LEVEL`; libraries log
from WARNING, through the same handler.
"""

import json
import logging
import sys

LOGGER = "crowdtrust"


class JsonLines(logging.Handler):
    def __init__(self, stream=None):
        super().__init__()
        self.stream = stream or sys.stdout
        self._formatter = logging.Formatter()

    def payload(self, record: logging.LogRecord) -> dict:
        message = record.getMessage()
        fields = None
        if message.startswith("{"):
            try:
                parsed = json.loads(message)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                fields = parsed
        if fields is None:
            fields = {"message": message}
        line = {"severity": record.levelname, **fields, "logger": record.name}
        if record.exc_info:
            line["exception"] = self._formatter.formatException(record.exc_info)
        return line

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.stream.write(json.dumps(self.payload(record), ensure_ascii=False) + "\n")
            self.stream.flush()
        except Exception:  # noqa: BLE001 - logging never raises into the request
            self.handleError(record)


def configure(level: str = "INFO", stream=None) -> JsonLines:
    """Installs the handler on the root logger once (calling it again only changes the level)."""
    root = logging.getLogger()
    handler = next((h for h in root.handlers if isinstance(h, JsonLines)), None)
    if handler is None:
        handler = JsonLines(stream)
        root.addHandler(handler)
    if root.level == logging.NOTSET or root.level < logging.WARNING:
        root.setLevel(logging.WARNING)
    logging.getLogger(LOGGER).setLevel(level.upper())
    return handler
