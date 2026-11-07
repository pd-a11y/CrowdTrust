"""Log lines are JSON objects with a severity (system design 4.1.7, 4.2.5), so Cloud Logging reads
the request line and the metrics' events as fields."""

import io
import json
import logging

from backend import logs


def capture():
    stream = io.StringIO()
    handler = logs.JsonLines(stream)
    logger = logging.getLogger("crowdtrust.test")
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    logger.handlers = [handler]
    return logger, stream


def lines(stream):
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_a_json_message_becomes_fields_with_a_severity():
    logger, stream = capture()
    logger.info(json.dumps({"path": "/healthz", "status": 200, "ms": 3}))
    logger.warning(json.dumps({"event": "chain_balance_low", "wei": 1}))
    first, second = lines(stream)
    assert first == {
        "severity": "INFO",
        "path": "/healthz",
        "status": 200,
        "ms": 3,
        "logger": "crowdtrust.test",
    }
    assert second["severity"] == "WARNING" and second["event"] == "chain_balance_low"


def test_a_plain_message_and_an_exception_are_kept():
    logger, stream = capture()
    logger.error("plain {text")
    try:
        raise ValueError("boom")
    except ValueError:
        logger.exception("unhandled error")
    first, second = lines(stream)
    assert first == {"severity": "ERROR", "message": "plain {text", "logger": "crowdtrust.test"}
    assert second["message"] == "unhandled error" and "ValueError: boom" in second["exception"]


def test_configure_installs_one_handler_and_sets_the_services_level():
    first = logs.configure("debug")
    second = logs.configure("INFO")
    root = logging.getLogger()
    assert first is second
    assert sum(isinstance(h, logs.JsonLines) for h in root.handlers) == 1
    assert logging.getLogger(logs.LOGGER).level == logging.INFO
    assert root.level >= logging.WARNING
