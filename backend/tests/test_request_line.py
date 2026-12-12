"""The request line (system design 4.2.5, C.8): one JSON line per request with its id, path,
status and duration, the post id of a check, and the duration and error class of each external
call; never an IP address, an email or a post's text (4.1.7, 4.3.3)."""

import json
import logging
import re
from dataclasses import replace

import pytest

from backend import logs, metrics
from backend.api.verifier import VerifierUnavailable

from .conftest import auth
from .test_robustness import (
    BUSES,
    FAST,
    SCHED,
    Clock,
    FakeFactChecks,
    FakeMachine,
    FakeReader,
    ManyUsers,
    make,
)

POSTED = "1845000000000000000"
PAGE_TEXT = "Text the page shows about free buses."


@pytest.fixture
def lines(caplog):
    """The request lines written so far, read as JSON, in order."""
    caplog.set_level(logging.INFO, logger=logs.LOGGER)

    def read() -> list[dict]:
        return [
            json.loads(r.getMessage())
            for r in caplog.records
            if r.name == logs.LOGGER and r.getMessage().startswith('{"request_id"')
        ]

    return read


def line_of(lines, path: str, method: str = "POST") -> dict:
    """The last request line of `method path`."""
    found = [line for line in lines() if line["path"] == path and line["method"] == method]
    assert found, f"no request line for {method} {path}"
    return found[-1]


def call_of(line: dict, dependency: str) -> dict:
    (item,) = [item for item in line.get("calls", []) if item["dependency"] == dependency]
    return item


# ------------------------------------------------------------------ the post id of a check


def test_a_new_check_and_a_stored_one_name_their_post(lines):
    client, _ = make()
    first = client.post("/checks", json={"url": BUSES})
    assert first.status_code == 200
    assert line_of(lines, "/checks")["post_id"] == f"x:{POSTED}"
    assert client.post("/checks", json={"url": BUSES}).json()["from_cache"] is True
    assert line_of(lines, "/checks")["post_id"] == f"x:{POSTED}"


def test_a_check_that_fails_after_its_id_is_known_still_names_its_post(lines):
    client, _ = make(machine=FakeMachine("error"))
    assert client.post("/checks", json={"url": BUSES}).status_code == 503
    assert line_of(lines, "/checks")["post_id"] == f"x:{POSTED}"
    client, _ = make(FAST, reader=FakeReader("hang"))
    assert client.post("/checks", json={"url": BUSES}).status_code == 422
    assert line_of(lines, "/checks")["post_id"] == f"x:{POSTED}"


def test_a_page_text_fallback_names_the_texts_id_the_one_that_was_checked(lines):
    # X fails at once rather than hanging: the gate and the model then score the page text under
    # the design's limits, not under the short ones a hanging reader would need.
    client, _ = make(reader=FakeReader("http_5xx"))
    response = client.post("/checks", json={"url": BUSES, "page_text": PAGE_TEXT})
    assert response.status_code == 200
    post_id = response.json()["post_id"]
    assert post_id.startswith("text:")
    assert line_of(lines, "/checks")["post_id"] == post_id


def test_a_request_without_a_post_id_has_none_in_its_line(lines):
    client, _ = make()
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    # A body outside the contract never had an id (400), nor does a link that is not X's (422).
    assert client.post("/checks", json={"url": 5}).status_code == 400
    assert "post_id" not in line_of(lines, "/checks")
    assert client.post("/checks", json={"url": "https://example.com/a"}).status_code == 422
    assert "post_id" not in line_of(lines, "/checks")
    # Other routes carry the post in their path only.
    assert client.get(f"/posts/{post_id}").status_code == 200
    assert "post_id" not in line_of(lines, f"/posts/{post_id}", "GET")


# ------------------------------------------------------------------ the external calls


def test_a_check_lists_each_dependency_it_called_with_its_duration(lines):
    client, _ = make()
    client.post("/checks", json={"url": BUSES})
    line = line_of(lines, "/checks")
    assert [item["dependency"] for item in line["calls"]] == ["oembed", "fact_check_tools"]
    for item in line["calls"]:
        assert item["n"] == 1 and isinstance(item["ms"], int) and item["ms"] >= 0
        assert "errors" not in item
    # Pasted text calls no reader, and a route that calls nothing has no `calls`.
    client.post("/checks", json={"text": "A claim to check."})
    assert [i["dependency"] for i in line_of(lines, "/checks")["calls"]] == ["fact_check_tools"]
    client.get("/health")
    assert "calls" not in line_of(lines, "/health", "GET")


def test_a_reader_that_hangs_is_a_timeout_with_the_time_waited(lines):
    client, _ = make(FAST, reader=FakeReader("hang"))
    client.post("/checks", json={"url": BUSES})
    item = call_of(line_of(lines, "/checks"), "oembed")
    assert item["n"] == 1 and item["errors"] == {"timeout": 1}
    # The wait ended at the reader's limit, not when the reader would have answered.
    assert FAST.external_timeout_s * 1000 * 0.8 <= item["ms"] < 1000


def test_a_lookup_that_fails_is_an_error_and_a_private_post_is_an_answer(lines):
    client, _ = make(fact_checks=FakeFactChecks("error"))
    client.post("/checks", json={"url": BUSES})
    line = line_of(lines, "/checks")
    assert call_of(line, "fact_check_tools")["errors"] == {"error": 1}
    assert "errors" not in call_of(line, "oembed")
    client, _ = make(reader=FakeReader("private"))
    client.post("/checks", json={"url": BUSES})
    assert "errors" not in call_of(line_of(lines, "/checks"), "oembed")


def test_a_recheck_run_sums_its_lookups_in_one_item(lines):
    facts, clock = FakeFactChecks("error"), Clock()
    client, _ = make(fact_checks=facts, clock=clock)
    for n in range(4):
        client.post("/checks", json={"text": f"Claim number {n}."})
    clock.advance(days=1)
    facts.mode = "ok"
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 4
    line = line_of(lines, "/internal/recheck")
    assert line["calls"] == [
        {"dependency": "fact_check_tools", "n": 4, "ms": call_of(line, "fact_check_tools")["ms"]}
    ]


def test_the_token_check_and_the_deletion_of_the_identity_are_auth_calls(lines):
    client, _ = make()
    client.get("/me", headers=auth("tok-alice"))
    assert call_of(line_of(lines, "/me", "GET"), "auth")["n"] == 1
    client.delete("/me", headers=auth("tok-alice"))
    # The token, then the account at the identity provider.
    item = call_of(line_of(lines, "/me", "DELETE"), "auth")
    assert item["n"] == 2 and "errors" not in item
    # A token the provider refuses is its answer, not its failure.
    assert client.get("/me", headers=auth("tok-wrong")).status_code == 401
    item = call_of(line_of(lines, "/me", "GET"), "auth")
    assert item["n"] == 1 and "errors" not in item


def test_keys_the_provider_cannot_give_are_the_error_class_keys(lines):
    class KeysGone(ManyUsers):
        gone = False

        def verify(self, token):
            if self.gone:
                raise VerifierUnavailable("the key URL answered 503")
            return super().verify(token)

    verifier = KeysGone()
    client, _ = make(verifier=verifier)
    verifier.gone = True
    assert client.get("/me", headers=auth("tok-alice")).status_code == 503
    assert call_of(line_of(lines, "/me", "GET"), "auth")["errors"] == {"keys": 1}


def test_outside_a_request_recording_does_nothing():
    metrics.record_call("oembed", 0.0, "error")
    metrics.set_post_id("x:1")
    record, token = metrics.start_request()
    try:
        metrics.record_call("chain", 0.0)
        metrics.record_call("chain", 0.0, "error")
    finally:
        metrics.end_request(token)
    metrics.record_call("chain", 0.0)
    assert [(i["n"], i.get("errors")) for i in record.calls()] == [(2, {"error": 1})]
    assert record.post_id is None


# ------------------------------------------------------------------ every request has its line


def test_a_request_whose_handler_raises_still_has_its_line_at_503(lines):
    client, _ = make()
    client.app.state.service.checks._author = lambda handle: 1 / 0
    assert client.post("/checks", json={"url": BUSES}).status_code == 503
    line = line_of(lines, "/checks")
    assert line["status"] == 503 and line["post_id"] == f"x:{POSTED}"
    assert call_of(line, "oembed")["n"] == 1


def test_an_exception_of_a_middleware_is_503_too_with_one_line_and_one_record(lines, caplog):
    """The last handler, outside every middleware, answers what a middleware raises."""
    client, _ = make(replace(FAST, maintenance_mode=True))
    count = client.app.state.service.metrics
    event = count.event

    def broken(name, **fields):
        if name == "maintenance_503":
            raise ZeroDivisionError
        event(name, **fields)

    count.event = broken
    response = client.post("/checks", json={"url": BUSES})
    assert response.status_code == 503 and response.json()["code"] == "service_unavailable"
    assert response.json()["message"] == "Something went wrong."
    assert line_of(lines, "/checks")["status"] == 503 and len(lines()) == 1
    assert [r.getMessage() for r in caplog.records if r.exc_info] == ["unhandled error"]
    assert count.snapshot()["unhandled_error"] == 1


EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
IPV6 = re.compile(r"\b[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{0,4}){2,7}\b")


@pytest.mark.threat("personal_data")
def test_no_line_of_a_run_of_many_routes_holds_an_email_an_ip_or_a_posts_text(caplog):
    """4.3.3: the whole log of a session, matched for emails and IP addresses, has no hit, and no
    line carries a post's text."""
    caplog.set_level(logging.INFO, logger=logs.LOGGER)
    clock = Clock()
    client, _ = make(verifier=ManyUsers(), clock=clock)
    forwarded = {"X-Forwarded-For": "203.0.113.9, 2001:db8::1"}
    text = "The city will close every library next week."
    checked = client.post("/checks", json={"text": text}, headers=forwarded).json()
    post_id = checked["post_id"]
    linked = client.post("/checks", json={"url": BUSES, "page_text": PAGE_TEXT}).json()
    client.post(f"/posts/{linked['post_id']}/vote", json={"vote": "fake"}, headers=auth("tok-bob"))
    client.get(f"/posts/{post_id}", headers=auth("tok-alice"))
    client.get(f"/posts/{post_id}/history")
    client.post(
        f"/posts/{post_id}/reports",
        json={"option": "other", "note": "Mail me at someone@example.org"},
        headers=forwarded,
    )
    client.get("/me", headers=auth("tok-alice"))
    client.get("/me/votes", headers=auth("tok-bob"))
    client.delete("/me", headers=auth("tok-bob"))
    clock.advance(days=1)
    client.post("/internal/recheck", headers=SCHED)
    client.post("/internal/chain/batch", headers=SCHED)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert logged.count('"request_id"') >= 12
    assert EMAIL.findall(logged) == []
    assert IPV4.findall(logged) == [] and IPV6.findall(logged) == []
    for words in (text, "Buses are free.", PAGE_TEXT, "Mail me"):
        assert words not in logged
