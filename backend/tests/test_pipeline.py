"""Pipeline (figure 4.4): step 1, reading the post, and the steps of `run`, each under its time
limit and degrading as table 4.9 says. Fakes only: no network, no store."""

import threading
import time
from concurrent.futures import Future
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from backend.metrics import Metrics
from backend.pipeline.budget import Budgets, Deadline, StepFailed, StepTimeout
from backend.pipeline.interfaces import (
    CheckRequest,
    FactCheckResult,
    GateResult,
    MachineResult,
    ReadPost,
    ReasonItem,
    Unreadable,
    text_hash,
)
from backend.pipeline.pipeline import (
    DeadlinePassed,
    GateUnavailable,
    Pipeline,
    ScoreUnavailable,
    not_searched,
    nothing_found,
)
from backend.settings import Settings

URL = "https://x.com/sample_city_news/status/1845000000000000000"
POST = ReadPost("x", "oembed", URL, "sample_city_news", "2026-10-12T08:30:00Z", "Buses are free.")
FOUND = FactCheckResult(
    found=True,
    applies=False,
    stance="unclear",
    claim_hash=text_hash("Buses are free."),
    claim_text="Buses are free.",
    rating_text="Missing context",
    mapped_score=50,
    publisher="Sample Fact Desk",
    review_url="https://factdesk.example/checks/buses",
    review_date="2026-10-11",
)
NOW = datetime(2026, 10, 12, 4, 0, tzinfo=UTC)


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
    return pipeline.run(POST, None, override_gate, now=NOW)


# ------------------------------------------------------------------ run


def test_a_gate_that_stops_the_check_ends_it_before_the_score():
    machine = Machine()
    outcome = run(make(gate=Gate("no_claim"), machine=machine))
    assert (outcome.gate.status, outcome.machine, outcome.fact_check) == ("no_claim", None, None)
    assert machine.calls == 0


def test_an_overridden_gate_goes_on_to_the_score():
    outcome = run(make(gate=Gate("no_claim")), override_gate=True)
    assert outcome.gate.status == "no_claim" and outcome.machine is not None


def test_a_gate_that_fails_gives_no_result_and_no_score_is_asked_for():
    # Table 4.9: a failed gate is not a pass.
    machine = Machine()
    pipeline = make(gate=Gate(error=True), machine=machine)
    with pytest.raises(GateUnavailable) as failed:
        run(pipeline)
    assert machine.calls == 0
    # The service counts the failed attempt under the post's id; the pipeline says how it failed.
    assert failed.value.kind == "error"


def test_a_machine_score_that_fails_raises_score_unavailable():
    pipeline = make(machine=Machine(error=True))
    with pytest.raises(ScoreUnavailable) as failed:
        run(pipeline)
    assert failed.value.kind == "error"


def test_a_timeout_error_a_step_raises_itself_is_its_failure_not_the_limits():
    """Budgets.wait: the step answered, with an exception of the class a wait's end has too."""

    def step():
        raise TimeoutError("the step's own")

    with pytest.raises(StepFailed) as failed:
        Budgets().run("gate", step, 5.0)
    assert isinstance(failed.value.cause, TimeoutError)


def test_a_step_that_ends_just_after_its_wait_ran_out_is_still_a_timeout():
    class EndsLate(Future):
        def result(self, timeout=None):
            self.set_result("late")
            raise TimeoutError

    with pytest.raises(StepTimeout):
        Budgets().wait("machine", EndsLate(), 0.1)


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
    outcome = run(pipeline)
    assert outcome.machine is not None
    assert outcome.fact_check == not_searched()
    assert (outcome.fact_check.searched, outcome.fact_check.last_searched_at) == (False, None)
    # The degraded check itself is counted by the service, once the check is stored.
    assert pipeline.metrics.snapshot()["external_failure:error"] == 1


def test_a_lookup_that_answers_is_searched():
    outcome = run(make())
    # The module's record, with the time of the search from the service's clock.
    assert outcome.fact_check == replace(FOUND, last_searched_at="2026-10-12T04:00:00Z")
    assert outcome.fact_check.searched is True
    assert outcome.machine.m == 54 and outcome.gate == GateResult("pass", None)


def test_the_lookup_and_the_model_wait_under_one_limit_not_one_each():
    """4.2.4: N is taken once before both start, so a model that answers late in N leaves the
    lookup only what is left of N, not N again."""
    done = threading.Event()

    class SlowMachine(Machine):
        def score(self, post, author):
            time.sleep(0.6)
            return super().score(post, author)

    class HangingFactChecks(FactChecks):
        def lookup(self, post):
            done.wait(5)
            return FOUND

    pipeline = Pipeline(
        gate=Gate(),
        fact_checks=HangingFactChecks(),
        machine=SlowMachine(),
        settings=Settings(firebase_project_id="test", external_timeout_s=1.0),
        metrics=Metrics(),
    )
    started = time.monotonic()
    outcome = pipeline.run(POST, None, False)
    elapsed = time.monotonic() - started
    done.set()
    assert outcome.machine is not None and outcome.fact_check.searched is False
    # One N is 1 s; a fresh N for the lookup after the model would be 1.6 s. The model has 0.4 s
    # to spare, so a busy machine does not fail it.
    assert elapsed < 1.4, elapsed


def test_a_recheck_lookup_that_fails_is_counted_and_not_searched():
    pipeline = make(facts=FactChecks(error=True))
    assert pipeline.lookup(POST, NOW) == not_searched()
    assert pipeline.metrics.snapshot()["external_failure:error"] == 1


def test_a_lookup_that_finds_nothing_is_a_record_searched_now():
    class NothingFound(FactChecks):
        def lookup(self, post):
            return None

    found = make(facts=NothingFound()).lookup(POST, NOW)
    assert found == nothing_found("2026-10-12T04:00:00Z")
    assert (found.found, found.applies, found.searched) == (False, False, True)
    assert make().lookup(POST, NOW) == replace(FOUND, last_searched_at="2026-10-12T04:00:00Z")


@pytest.mark.parametrize(
    "broken",
    [
        replace(FOUND, applies=True, stance="supports", mapped_score=60),
        replace(FOUND, mapped_score=60),
        replace(FOUND, applies=True, stance="supports", mapped_score=10.0),
        replace(FOUND, mapped_score=True),
        replace(FOUND, stance="agree"),
        replace(FOUND, applies=True, stance="refutes", mapped_score=10),
        replace(FOUND, applies=True, stance="unclear", mapped_score=10),
        replace(FOUND, applies=True, stance=None, mapped_score=10),
        replace(FOUND, applies=True, stance="supports", mapped_score=None),
        replace(FOUND, claim_hash=None),
        replace(FOUND, found=False, applies=True, stance="supports", mapped_score=10),
        replace(FOUND, review_date="2026-10-11T08:00:00Z"),
        replace(FOUND, review_date="2026-W42-3"),
        {"found": True, "applies": False},
    ],
    ids=[
        "score_outside_the_table",
        "score_outside_the_table_not_applying",
        "score_not_an_integer",
        "score_a_boolean",
        "stance_outside_its_values",
        "applies_to_a_post_that_refutes",
        "applies_to_a_post_whose_stance_is_unclear",
        "applies_without_a_stance",
        "applies_without_a_rating_in_the_table",
        "no_claim_hash",
        "applies_not_found",
        "review_time",
        "review_week_date",
        "dict",
    ],
)
def test_a_result_that_breaks_the_record_is_a_failed_lookup(broken):
    """B.10: a result the record's rules forbid counts as a failed lookup, at a first check and at
    a recheck alike, so nothing of it is stored. A score or a stance the API's record does not
    have would make the post unreadable; a verdict that applies to a post that does not support
    the claim would give a debunking post the claim's rating (FR-FC-2), and one without a rating
    in the table would read as a verdict that sets no score (FR-FC-3)."""

    class Broken(FactChecks):
        def lookup(self, post):
            return broken

    pipeline = make(facts=Broken())
    assert run(pipeline).fact_check == not_searched()
    assert pipeline.lookup(POST, NOW) == not_searched()
    assert pipeline.metrics.snapshot()["external_failure:error"] == 2


def test_a_rating_outside_the_table_or_a_mixed_one_is_a_valid_result():
    """A rating outside the table is a fact-check found that applies no verdict (FR-FC-3); a
    mixed one, 50, is a verdict like any other."""
    for applies, mapped_score in ((False, None), (True, 50)):

        class Rated(FactChecks):
            def lookup(self, post, applies=applies, mapped_score=mapped_score):
                return replace(FOUND, applies=applies, stance="supports", mapped_score=mapped_score)

        assert make(facts=Rated()).lookup(POST, NOW).searched is True


def test_the_seam_keeps_the_scores_and_stances_the_api_answers():
    """The seam's lists are the API record's (B.10): a value the seam lets through is one the
    API can answer, and every one the API can answer gets through."""
    import typing

    from backend.api.models import FactCheck
    from backend.pipeline.interfaces import MAPPED_SCORES, STANCES

    def values(field):
        [literal] = [arg for arg in typing.get_args(field.annotation) if arg is not type(None)]
        return set(typing.get_args(literal))

    assert values(FactCheck.model_fields["mapped_score"]) == set(MAPPED_SCORES)
    assert values(FactCheck.model_fields["stance"]) == set(STANCES)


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


def test_the_reader_leaves_the_page_text_to_the_service():
    # What the check does with the page text is the service's to decide (table 4.9).
    for error, reason in ((Unreadable("deleted"), "deleted"), (RuntimeError("503"), "unavailable")):
        pipeline = make(reader=Reader(error))
        with pytest.raises(Unreadable) as raised:
            pipeline.read(CheckRequest(url=URL, page_text="Text the page shows."))
        assert raised.value.reason == reason


@pytest.mark.parametrize("step", ["reader", "gate", "machine", "fact_checks"])
def test_a_wait_cut_to_what_is_left_of_t_that_runs_out_is_t_passing_whatever_the_clock_reads(step):
    """4.2.1: a step waits at most what is left of T. When that shorter wait runs out, T ran out,
    also when a coarse clock still reads a moment before it: the check ends with DeadlinePassed,
    never with the step's own failure (for the reader, a 422 that says X did not answer)."""
    released = threading.Event()

    def hang(*_):
        released.wait(5)
        raise RuntimeError("released too late to matter")

    reader, gate, machine, facts = Reader(), Gate(), Machine(), FactChecks()
    if step == "reader":
        reader.read = hang
    elif step == "gate":
        gate.check = hang
    elif step == "machine":
        machine.score = hang
    else:
        facts.lookup = hang
    pipeline = Pipeline(
        reader=reader,
        gate=gate,
        fact_checks=facts,
        machine=machine,
        # Each step's own limit is far over the 0.2 s that are left of T.
        settings=Settings(firebase_project_id="test", external_timeout_s=5.0, gate_timeout_s=5.0),
        metrics=Metrics(),
    )
    # A clock that never moves: T always has 0.2 s left and never reads as passed.
    frozen = Deadline(0.2, clock=lambda: 100.0)
    try:
        with pytest.raises(DeadlinePassed):
            if step == "reader":
                pipeline.read(CheckRequest(url=URL), frozen)
            else:
                pipeline.run(POST, None, False, frozen, NOW)
    finally:
        released.set()
