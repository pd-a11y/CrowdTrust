"""The client's report of the posts it failed to recognise (system design table 4.10, appendix
B.13): a post the extension cannot recognise never reaches the backend, so the client sends its
count in the header X-Client-Recognition-Failures with its next request, and the API layer logs one
event `client_recognition_failures` with the count and the client's version. A value that is not a
whole number from 1 to 99 is ignored and the request is answered as without the header."""

import json
import logging
from dataclasses import replace

import pytest

from backend import logs

from .test_robustness import BUSES, STEADY, FakeReader, make

HEADER = "X-Client-Recognition-Failures"
EVENT = "client_recognition_failures"


@pytest.fixture
def logged(caplog):
    """Every JSON line logged so far, read back as a dict, in order."""
    caplog.set_level(logging.INFO, logger=logs.LOGGER)

    def read() -> list[dict]:
        return [
            json.loads(r.getMessage())
            for r in caplog.records
            if r.name == logs.LOGGER and r.getMessage().startswith("{")
        ]

    return read


def reports(logged) -> list[dict]:
    """The events `client_recognition_failures`, as their fields without the name."""
    found = []
    for line in logged():
        if line.get("event") == EVENT:
            found.append({k: v for k, v in line.items() if k != "event"})
    return found


def request_lines(logged, path: str) -> list[dict]:
    """The request lines of `path`, in order."""
    return [line for line in logged() if "request_id" in line and line["path"] == path]


def test_a_request_with_the_header_logs_the_count_and_the_clients_version_once(logged):
    client, _ = make()
    response = client.get("/health", headers={HEADER: "3", "X-Client-Version": "extension-0.9.2"})
    assert response.status_code == 200
    assert reports(logged) == [{"count": 3, "client_version": "extension-0.9.2"}]
    assert client.app.state.service.metrics.snapshot()[EVENT] == 1


def test_without_a_version_the_event_has_the_count_alone(logged):
    client, _ = make()
    client.get("/health", headers={HEADER: "99"})
    assert reports(logged) == [{"count": 99}]


def test_a_long_client_version_is_cut_in_the_event_as_in_the_request_line(logged):
    client, _ = make()
    client.get("/health", headers={HEADER: "1", "X-Client-Version": "v" * 300})
    assert reports(logged) == [{"count": 1, "client_version": "v" * 64}]


def test_a_request_without_the_header_logs_no_report(logged):
    client, _ = make()
    client.get("/health", headers={"X-Client-Version": "extension-0.9.2"})
    client.post("/checks", json={"url": BUSES})
    assert reports(logged) == []


def test_a_route_that_fails_still_logs_the_report(logged):
    """The report is about the client, not about the request it came with."""
    client, _ = make(reader=FakeReader("private"))
    assert client.get("/posts/x:1", headers={HEADER: "2"}).status_code == 404
    unreadable = client.post("/checks", json={"url": BUSES}, headers={HEADER: "4"})
    assert unreadable.status_code == 422
    assert reports(logged) == [{"count": 2}, {"count": 4}]


def test_a_handler_that_raises_and_a_request_held_by_maintenance_still_log_the_report(logged):
    """The client stops counting once it is answered, with a 503 as with a 200: a report lost with
    the failed request would never be sent again."""
    client, _ = make()
    client.app.state.service.checks._author = lambda handle: 1 / 0
    raised = client.post("/checks", json={"url": BUSES}, headers={HEADER: "7"})
    assert raised.status_code == 503
    held, _ = make(replace(STEADY, maintenance_mode=True))
    assert held.get("/posts/x:1", headers={HEADER: "8"}).status_code == 503
    assert reports(logged) == [{"count": 7}, {"count": 8}]


@pytest.mark.parametrize(
    "value",
    [
        "0",
        "-1",
        "100",
        "2.5",
        "three",
        pytest.param("", id="empty"),
        pytest.param("9" * 4000, id="very-long"),
        "05",
        "+5",
        "1e1",
    ],
)
def test_a_value_that_is_not_a_whole_number_from_1_to_99_is_ignored(logged, value):
    client, _ = make()
    checked = client.post("/checks", json={"url": BUSES}, headers={HEADER: value})
    assert checked.status_code == 200
    post = f"/posts/{checked.json()['post_id']}"
    without = client.get(post)
    with_header = client.get(post, headers={HEADER: value})
    assert with_header.status_code == without.status_code == 200
    assert with_header.json() == without.json()
    assert reports(logged) == []
    assert EVENT not in client.app.state.service.metrics.snapshot()


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param([(HEADER, "3"), (HEADER, "4")], id="two-lines"),
        pytest.param([(HEADER, "3, 4")], id="one-line-two-values"),
    ],
)
def test_a_header_sent_twice_is_ignored_whether_or_not_a_proxy_joined_its_lines(logged, lines):
    client, _ = make()
    assert client.get("/health", headers=lines).status_code == 200
    assert reports(logged) == []
    assert EVENT not in client.app.state.service.metrics.snapshot()


def test_the_event_holds_no_ip_address_and_the_request_line_is_unchanged(logged):
    client, _ = make()
    forwarded = {"X-Forwarded-For": "203.0.113.9", "X-Client-Version": "web-1.4.0"}
    client.get("/health", headers=forwarded)
    client.get("/health", headers={**forwarded, HEADER: "6"})
    (report,) = reports(logged)
    assert set(report) == {"count", "client_version"}
    assert "203.0.113.9" not in json.dumps(report)
    without, with_header = request_lines(logged, "/health")
    assert set(without) == set(with_header)
    assert {k: v for k, v in with_header.items() if k not in ("request_id", "ms")} == {
        k: v for k, v in without.items() if k not in ("request_id", "ms")
    }
