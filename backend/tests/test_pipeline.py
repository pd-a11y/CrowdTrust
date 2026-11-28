"""Pipeline (figure 4.4): step 1, reading the post, and the steps of `run`, each under its time
limit and degrading as table 4.9 says. Fakes only: no network, no store."""

import pytest

from backend.metrics import Metrics
from backend.pipeline.budget import StepFailed
from backend.pipeline.interfaces import (
    CheckRequest,
    GateResult,
    MachineResult,
    ReadPost,
    ReasonItem,
    Unreadable,
    text_hash,
)
from backend.pipeline.pipeline import Pipeline, ScoreUnavailable
from backend.settings import Settings

URL = "https://x.com/sample_city_news/status/1845000000000000000"
POST = ReadPost("x", "oembed", URL, "sample_city_news", "2026-10-12T08:30:00Z", "Buses are free.")
FOUND = {"found": True, "applies": False}


class Reader:
    def __init__(self, error=None):
        self.error = error

    def read(self, url):
        if self.error:
            raise self.error
        return POST


class Gate:
    def __init__(self, status="pass", error=False):
        self.status, self.error = status, error

    def check(self, text):
        if self.error:
            raise RuntimeError("the gate broke")
        return GateResult(self.status, None if self.status == "pass" else "No claim to check.")


class FactChecks:
    def __init__(self, error=False):
        self.error = error

    def lookup(self, post):
        if self.error:
            raise RuntimeError("Fact Check Tools answered 503")
        return FOUND


class Machine:
    def __init__(self, error=False):
        self.error = error
        self.calls = 0

    def score(self, post, author):
        self.calls += 1
        if self.error:
            raise RuntimeError("the model broke")
        return MachineResult(
            m=54,
            c=54,
            s=None,
            website_rating=None,
            author=author,
            items=[ReasonItem("content", 4, "Reads like news.")],
            text_sha256=text_hash(post.text),
        )


def make(reader=None, gate=None, facts=None, machine=None):
    return Pipeline(
        reader=reader or Reader(),
        gate=gate or Gate(),
        fact_checks=facts or FactChecks(),
        machine=machine or Machine(),
        settings=Settings(firebase_project_id="test", external_timeout_s=1.0, gate_timeout_s=1.0),
        metrics=Metrics(),
    )


def run(pipeline, override_gate=False):
    stages = []
    outcome = pipeline.run(POST, None, override_gate, on_stage=stages.append)
    return outcome, stages


# ------------------------------------------------------------------ run


def test_a_gate_that_stops_the_check_ends_it_before_the_score():
    machine = Machine()
    outcome, stages = run(make(gate=Gate("no_claim"), machine=machine))
    assert (outcome.gate.status, outcome.gate_failed, outcome.machine) == ("no_claim", False, None)
    assert (outcome.fact_check, outcome.searched) == (None, False)
    assert stages == ["checking_claim"] and machine.calls == 0


def test_an_overridden_gate_goes_on_to_the_score():
    outcome, stages = run(make(gate=Gate("no_claim")), override_gate=True)
    assert outcome.gate.status == "no_claim" and outcome.machine is not None
    assert stages == ["checking_claim", "scoring"]


def test_a_gate_that_fails_counts_as_pass_and_is_marked():
    pipeline = make(gate=Gate(error=True))
    outcome, stages = run(pipeline)
    assert (outcome.gate, outcome.gate_failed) == (GateResult("pass", None), True)
    assert outcome.machine is not None and stages == ["checking_claim", "scoring"]
    assert pipeline.metrics.snapshot()["degraded_check:gate_failed"] == 1


def test_a_machine_score_that_fails_raises_score_unavailable():
    pipeline = make(machine=Machine(error=True))
    with pytest.raises(ScoreUnavailable):
        run(pipeline)
    assert pipeline.metrics.snapshot()["check_failed:error"] == 1


def test_a_machine_score_of_another_text_fails_too():
    class OtherText(Machine):
        def score(self, post, author):
            result = super().score(post, author)
            result.text_sha256 = text_hash("Another text.")
            return result

    with pytest.raises(ScoreUnavailable):
        run(make(machine=OtherText()))


def test_a_lookup_that_fails_leaves_the_post_not_searched():
    pipeline = make(facts=FactChecks(error=True))
    outcome, _ = run(pipeline)
    assert outcome.machine is not None
    assert (outcome.fact_check, outcome.searched) == (None, False)
    counts = pipeline.metrics.snapshot()
    assert counts["external_failure:error"] == 1 and counts["degraded_check:searched_false"] == 1


def test_a_lookup_that_answers_is_searched():
    outcome, _ = run(make())
    assert (outcome.fact_check, outcome.searched) == (FOUND, True)
    assert outcome.machine.m == 54 and outcome.gate_failed is False


def test_a_recheck_lookup_that_fails_is_counted_and_raised():
    pipeline = make(facts=FactChecks(error=True))
    with pytest.raises(StepFailed):
        pipeline.lookup(POST)
    assert pipeline.metrics.snapshot()["external_failure:error"] == 1


# ------------------------------------------------------------------ read


def test_pasted_text_is_read_as_it_is_without_the_reader():
    post = make(reader=Reader(RuntimeError("never called"))).read(
        CheckRequest(text="  Buses are free.  ")
    )
    assert post == ReadPost("text", "pasted", None, None, None, "Buses are free.")


def test_a_link_is_read_by_the_reader():
    assert make().read(CheckRequest(url=URL)) == POST


@pytest.mark.parametrize(
    "error, reason, failures",
    [(Unreadable("private"), "private", 0), (RuntimeError("X answered 503"), "unavailable", 1)],
    ids=["private", "unavailable"],
)
def test_an_unreadable_link_without_page_text_is_unreadable(error, reason, failures):
    pipeline = make(reader=Reader(error))
    with pytest.raises(Unreadable) as raised:
        pipeline.read(CheckRequest(url=URL))
    assert raised.value.reason == reason
    assert pipeline.metrics.snapshot().get("external_failure:error", 0) == failures


def test_an_unreadable_link_with_page_text_is_read_from_the_page():
    pipeline = make(reader=Reader(Unreadable("private")))
    post = pipeline.read(CheckRequest(url=URL, page_text=" Text the page shows. "))
    assert post == ReadPost("x", "page_text", URL, None, None, "Text the page shows.")
