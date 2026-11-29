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
    logger.info(json.dumps({"path": "/health", "status": 200, "ms": 3}))
    logger.warning(json.dumps({"event": "chain_balance_low", "wei": 1}))
    first, second = lines(stream)
    assert first == {
        "severity": "INFO",
        "path": "/health",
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


def request_lines(caplog):
    return [
        json.loads(r.getMessage())
        for r in caplog.records
        if r.name == logs.LOGGER and r.getMessage().startswith('{"request_id"')
    ]


def test_the_request_line_carries_the_clients_version_and_no_other_header(caplog):
    """4.1.3: X-Client-Version tells the logs apart by client version; nothing else of the
    headers is written."""
    from fastapi.testclient import TestClient

    from backend.main import create_app

    from .conftest import FakeVerifier

    client = TestClient(create_app(verifier=FakeVerifier()))
    with caplog.at_level(logging.INFO, logger=logs.LOGGER):
        client.get(
            "/health",
            headers={
                "X-Client-Version": "extension-0.9.1",
                "Authorization": "Bearer tok-alice",
                "X-Forwarded-For": "203.0.113.9",
                "User-Agent": "Sample/1.0",
            },
        )
        client.get("/health")
    with_version, without = request_lines(caplog)
    assert with_version["client_version"] == "extension-0.9.1"
    assert set(with_version) == {"request_id", "method", "path", "status", "ms", "client_version"}
    assert "client_version" not in without
    text = json.dumps(with_version)
    assert "tok-alice" not in text and "203.0.113.9" not in text and "Sample/1.0" not in text


def test_a_long_client_version_is_cut_in_the_log_line_not_refused(caplog):
    from fastapi.testclient import TestClient

    from backend.main import create_app

    from .conftest import FakeVerifier

    client = TestClient(create_app(verifier=FakeVerifier()))
    with caplog.at_level(logging.INFO, logger=logs.LOGGER):
        assert client.get("/health", headers={"X-Client-Version": "v" * 300}).status_code == 200
    (line,) = request_lines(caplog)
    assert line["client_version"] == "v" * 64
