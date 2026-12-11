"""The events table 4.10 counts from the log (system design 4.2.5): the rate limiter's refusals,
every answered check, the degraded ones, the failed attempts and the posts that reached
check_failed, and one summary per scheduled run. No event carries an IP address, an email, a uid,
a rate limit's key or a post's text."""

import json
import logging
import re
from dataclasses import replace

import pytest

from backend import logs
from backend.pipeline.interfaces import GateResult
from backend.service import jobs as jobs_module
from backend.service.post_id import text_post_id

from .conftest import auth, schema_errors
from .test_rate_limits import SMALL
from .test_rate_limits import make as make_limited
from .test_robustness import (
    BUSES,
    FAST,
    SCHED,
    STEADY,
    Clock,
    FakeFactChecks,
    FakeGate,
    FakeMachine,
    FakeReader,
    make,
)

POST = "x:1845000000000000000"
PAGE_TEXT = "Text the page shows about free buses."


@pytest.fixture
def events(caplog):
    """The events of one name logged so far, as their fields without the name."""
    caplog.set_level(logging.INFO, logger=logs.LOGGER)

    def read(name: str) -> list[dict]:
        found = []
        for record in caplog.records:
            message = record.getMessage()
            if record.name == logs.LOGGER and message.startswith("{"):
                fields = json.loads(message)
                if fields.pop("event", None) == name:
                    found.append(fields)
        return found

    return read


# ------------------------------------------------------------------ the rate limits


def test_each_limiter_logs_rate_limited_with_its_limit_and_window(events):
    client = make_limited()
    forwarded = {"X-Forwarded-For": "203.0.113.9"}
    for _ in range(4):
        client.post("/checks", json={"text": "A claim."}, headers=forwarded)
    for _ in range(3):
        client.post(f"/posts/{POST}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
        client.post(f"/posts/{POST}/feedback", json={"helpful": True}, headers=auth("tok-bob"))
        client.post(f"/posts/{POST}/reports", json={"option": "other", "note": ""})
    refused = events("rate_limited")
    assert sorted((e["limit"], e["window"]) for e in refused) == [
        ("checks", "minute"),
        ("feedback", "minute"),
        ("reports", "minute"),
        ("votes", "minute"),
    ]
    assert all(set(e) == {"limit", "window"} for e in refused)
    text = json.dumps(refused)
    assert "203.0.113.9" not in text and "alice" not in text and "__" not in text


def test_the_explanation_counts_under_the_checks_limit_and_the_day_is_its_own_event(events):
    client = make_limited(settings=replace(SMALL, checks_per_minute=100, checks_per_day=2))
    client.post("/checks", json={"text": "A claim."})
    client.get(f"/posts/{POST}/explanation")
    # Over the daily limit D the checks answer 503, not 429 (C.2).
    assert client.post("/checks", json={"text": "A claim."}).status_code == 503
    assert events("rate_limited") == []
    assert events("checks_daily_limit") == [{}]
    client = make_limited()
    for _ in range(4):
        client.get(f"/posts/{POST}/explanation")
    assert [(e["limit"], e["window"]) for e in events("rate_limited")] == [("checks", "minute")]


# ------------------------------------------------------------------ every answered check


def test_a_new_check_and_a_stored_one_are_each_one_check_done(events):
    client, _ = make()
    client.post("/checks", json={"url": BUSES})
    client.post("/checks", json={"url": BUSES})
    assert events("check_done") == [
        {
            "post_id": POST,
            "from_cache": False,
            "outcome": "scored",
            "searched": True,
            "read_via": "oembed",
        },
        {
            "post_id": POST,
            "from_cache": True,
            "outcome": "scored",
            "searched": True,
            "read_via": "oembed",
        },
    ]


class StoppingGate(FakeGate):
    def check(self, text):
        return self.act(GateResult("no_claim", "No claim to check."))


def test_a_gated_post_is_done_without_a_search_and_a_failed_one_is_not_done(events):
    client, _ = make(gate=StoppingGate())
    client.post("/checks", json={"text": "Good morning, everyone."})
    (done,) = events("check_done")
    assert (done["outcome"], done["searched"], done["read_via"]) == ("gated", None, "pasted")
    client, _ = make(machine=FakeMachine("error"))
    assert client.post("/checks", json={"url": BUSES}).status_code == 503
    assert len(events("check_done")) == 1


# ------------------------------------------------------------------ degraded checks


def test_a_lookup_that_failed_is_one_degraded_check_once_the_check_is_stored(events):
    client, _ = make(fact_checks=FakeFactChecks("error"))
    client.post("/checks", json={"url": BUSES})
    client.post("/checks", json={"url": BUSES})  # from the store: not degraded again
    assert events("degraded_check") == [{"kind": "searched_false", "post_id": POST}]
    assert [e["searched"] for e in events("check_done")] == [False, False]


def test_a_lookup_that_failed_in_a_check_never_stored_is_not_a_degraded_check(events):
    client, _ = make(fact_checks=FakeFactChecks("error"))
    service = client.app.state.service
    # Taken over before it closed: this request writes nothing (4.2.2).
    service.checks._close = lambda check, built: (False, None)
    assert client.post("/checks", json={"url": BUSES}).status_code == 503
    assert events("degraded_check") == []


def test_a_link_x_did_not_answer_for_is_unavailable_unless_its_page_text_came(events):
    client, _ = make(FAST, reader=FakeReader("hang"))
    assert client.post("/checks", json={"url": BUSES}).status_code == 422
    assert events("degraded_check") == [{"kind": "unavailable", "post_id": POST}]
    # With the page text the gate and the model run, so the reader is held instead of hanging
    # under short limits: N, the design's, ends the wait for it, and the gate and the model score
    # the text under the design's limits too. X not answering is then no degradation, and nor
    # is X failing at once.
    for reader in (FakeReader("held"), FakeReader("http_5xx")):
        client, _ = make(reader=reader)
        try:
            response = client.post("/checks", json={"url": BUSES, "page_text": PAGE_TEXT})
        finally:
            reader.release.set()
        assert response.status_code == 200
        assert len(events("degraded_check")) == 1
        assert events("check_done")[-1]["read_via"] == "page_text"
    # A private post is X's answer, not a degradation.
    client, _ = make(reader=FakeReader("private"))
    assert client.post("/checks", json={"url": BUSES}).status_code == 422
    assert len(events("degraded_check")) == 1


# ------------------------------------------------------------------ failed attempts, check_failed


def test_each_failed_attempt_names_its_post_and_step(events):
    client, _ = make(machine=FakeMachine("error"))
    client.post("/checks", json={"url": BUSES})
    client, _ = make(gate=FakeGate("error"))
    client.post("/checks", json={"text": "A claim."})
    attempts = events("check_attempt_failed")
    assert [(e["step"], e["kind"]) for e in attempts] == [("machine", "error"), ("gate", "error")]
    assert attempts[0]["post_id"] == POST and attempts[1]["post_id"].startswith("text:")


def test_a_check_the_model_was_too_busy_for_is_logged_as_busy_and_never_as_check_failed(events):
    client, pipeline = make(replace(STEADY, external_timeout_s=0.05))
    with pipeline.inference.prediction():
        for _ in range(4):
            assert client.post("/checks", json={"text": "A claim."}).status_code == 503
    attempts = [(e["step"], e["kind"], e["post_id"]) for e in events("check_attempt_failed")]
    assert attempts == [("machine", "busy", text_post_id("A claim."))] * 4
    assert events("check_failed") == []


def test_check_failed_is_logged_once_when_the_third_model_failure_is_reached(events):
    client, _ = make(machine=FakeMachine("error"))
    for _ in range(2):
        assert client.post("/checks", json={"url": BUSES}).status_code == 503
    assert events("check_failed") == []
    assert client.post("/checks", json={"url": BUSES}).status_code == 503
    assert events("check_failed") == [{"post_id": POST, "model_version": "stub-0"}]
    # The requests refused after it run nothing and log it no more.
    assert client.post("/checks", json={"url": BUSES}).status_code == 422
    assert len(events("check_failed")) == 1
    assert len(events("check_attempt_failed")) == 3


def test_failures_of_the_gate_never_make_a_post_check_failed(events):
    client, _ = make(gate=FakeGate("error"))
    for _ in range(4):
        assert client.post("/checks", json={"url": BUSES}).status_code == 503
    assert events("check_failed") == []


# ------------------------------------------------------------------ the scheduled runs


@pytest.mark.parametrize(
    "path", ["/internal/recheck", "/internal/chain/batch", "/internal/chain/daily"]
)
def test_every_run_logs_its_summary_once_as_the_route_returns_it(events, path):
    clock = Clock()
    client, _ = make(fact_checks=FakeFactChecks("error"), clock=clock)
    client.post("/checks", json={"url": BUSES})
    clock.advance(days=1)
    response = client.post(path, headers=SCHED)
    assert response.status_code == 200
    (summary,) = events("run_summary")
    assert summary == response.json()
    assert schema_errors("RunSummary", summary) == []


def test_a_recheck_stopped_by_a_lost_lease_still_logs_its_summary(events):
    clock = Clock()

    class TakingOver(FakeFactChecks):
        """The lookup outlives the run's lease, and another run takes the job over."""

        store = None

        def lookup(self, post):
            if self.store is not None:
                registration = self.store.get_job("recheck")
                registration.run_id = "run_other"
                self.store.put_job(registration)
            return super().lookup(post)

    facts = TakingOver("error")
    client, _ = make(fact_checks=facts, clock=clock)
    client.post("/checks", json={"url": BUSES})
    facts.store, facts.mode = client.app.state.service.store, "ok"
    clock.advance(days=1)
    response = client.post("/internal/recheck", headers=SCHED)
    assert (response.json()["processed"], response.json()["failed"]) == (0, 0)
    assert events("run_summary") == [response.json()]
    assert len(events("lease_lost")) == 1


def test_a_trigger_refused_with_409_runs_nothing_and_logs_no_summary(events):
    client, _ = make(replace(STEADY, task_lease_s=60.0))
    service = client.app.state.service
    service.leases.claim("recheck", 60.0)  # a run that holds the lease
    assert client.post("/internal/recheck", headers=SCHED).status_code == 409
    assert events("run_summary") == []


def test_every_settlement_counts_in_the_services_metrics(monkeypatch):
    client, _ = make()
    service = client.app.state.service
    assert service.checks.settlement.metrics is service.metrics
    made = []
    original = jobs_module.Settlement

    def settlement(crowd, metrics=None):
        made.append(metrics)
        return original(crowd, metrics)

    monkeypatch.setattr(jobs_module, "Settlement", settlement)
    client.post("/internal/recheck", headers=SCHED)
    assert made == [service.metrics]


EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def test_no_event_carries_a_uid_an_email_or_a_posts_text(events, caplog):
    client, _ = make(fact_checks=FakeFactChecks("error"))
    text = "Every library in the city closes next week."
    client.post("/checks", json={"text": text})
    client.post(f"/posts/{POST}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    client.delete("/me", headers=auth("tok-alice"))
    logged = "\n".join(r.getMessage() for r in caplog.records if '"event"' in r.getMessage())
    assert "check_done" in logged
    assert EMAIL.findall(logged) == []
    assert text not in logged and '"alice"' not in logged
