"""Pipeline (figure 4.4): holds one of each of the five interfaces and runs the steps of a new
check, each under its time limit (4.2.3), and says when a step missed it; the service decides what
the check does then (table 4.9).

`read` is step 1 (oEmbed, or pasted text, else Unreadable); `run` is the gate, then the fact-check
lookup and the machine score side by side under one limit (4.2.4); `lookup` is a recheck's search;
`explain` is the word-level explanation of a post's text (B.6, B.11, B.12). Every wait of a check
is also cut to what is left of the request's limit T (4.2.1), when the service passes it.
"""

import threading
import time
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime

from ..metrics import Metrics, record_call
from ..settings import Settings
from ..times import iso
from .budget import Budgets, Deadline, StepFailed, StepTimeout
from .crowd_module import CrowdModule
from .inference import Inference, Ticket
from .interfaces import (
    FACTORS,
    MAPPED_SCORES,
    STANCES,
    AuthorRecord,
    CheckRequest,
    Crowd,
    FactCheckResult,
    FactChecks,
    Gate,
    GateResult,
    MachineResult,
    MachineScorer,
    Reader,
    ReadPost,
    Unreadable,
    WordExplanation,
    text_hash,
)
from .stubs import StubFactChecks, StubGate, StubMachine, StubReader


def failure_kind(error: Exception) -> str:
    return "timeout" if isinstance(error, StepTimeout) else "error"


def answered(error: StepFailed) -> bool:
    """Whether the reader's failure is X's answer about the post (private, deleted), not X
    failing: such a call answered, and the request line records no error for it."""
    return isinstance(error.cause, Unreadable)


@dataclass
class Outcome:
    """What `run` found (figure 4.4: {gate, machine?, fact_check?})."""

    gate: GateResult
    # Both None when the gate stopped the check; otherwise the search's record is always there,
    # with `searched` False when the lookup failed.
    machine: MachineResult | None = None
    fact_check: FactCheckResult | None = None


def nothing_found(last_searched_at: str | None, searched: bool = True) -> FactCheckResult:
    """The record of a search that found nothing, or, with `searched` False, of one that failed
    (table 4.9: "not searched"): nothing found, nothing applies, every other field null."""
    return FactCheckResult(
        found=False,
        applies=False,
        stance=None,
        claim_hash=None,
        claim_text=None,
        rating_text=None,
        mapped_score=None,
        publisher=None,
        review_url=None,
        review_date=None,
        searched=searched,
        last_searched_at=last_searched_at,
    )


def not_searched() -> FactCheckResult:
    """The record of a lookup that failed or ran over its limit."""
    return nothing_found(None, searched=False)


def check_fact_check(result: FactCheckResult) -> None:
    """Raises ValueError when a module's result breaks the record's rules (B.10), so that it
    counts as a failed lookup, as a broken machine result fails the check:

    - a mapped score that is not one of the rating table's integers (10, 25, 50, 75, 90, or
      None for a rating outside it), or a stance other than supports, refutes or unclear (or
      None): the API's record has no other, so a post that stored one could not be read, and a
      score of 10.0 would enter the history's hash, which the 10 the API answers does not match;
    - a verdict that applies though nothing was found, to a post that does not support the claim
      (FR-FC-2), or without a rating in the table (FR-FC-3): a debunking post would take the
      claim's rating, and a verdict that sets no score would read as one that does;
    - a result found without its claim's hash: the hash is what marks a settled verdict on the
      post (I7), so without it a verdict could be settled twice;
    - a review date that is not a YYYY-MM-DD date: the settlement counts the votes cast before
      the day it names.
    """
    if not isinstance(result, FactCheckResult):
        raise ValueError(f"a lookup returned {type(result).__name__}, not a FactCheckResult")
    if result.mapped_score is not None and (
        type(result.mapped_score) is not int or result.mapped_score not in MAPPED_SCORES
    ):
        raise ValueError(f"a mapped score of {result.mapped_score!r} is not in the rating table")
    if result.stance not in (*STANCES, None):
        raise ValueError(f"the stance {result.stance!r} is not one of {', '.join(STANCES)}")
    if result.applies and not result.found:
        raise ValueError("a fact-check that applies must have been found")
    if result.applies and result.stance != "supports":
        raise ValueError("a verdict applies only to a post that supports the claim (FR-FC-2)")
    if result.applies and result.mapped_score is None:
        raise ValueError("a verdict applies only with a rating in the table (FR-FC-3)")
    if result.found and not result.claim_hash:
        raise ValueError("a fact-check found without its claim's hash")
    if result.review_date is not None and not _is_day(result.review_date):
        raise ValueError(f"the review date {result.review_date!r} is not YYYY-MM-DD")


def _is_day(value: object) -> bool:
    """Whether `value` is a date written YYYY-MM-DD, and nothing more: an ISO week date such as
    2026-W42-3, which date.fromisoformat also reads, is not."""
    if not isinstance(value, str) or len(value) != len("YYYY-MM-DD"):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _is_rating(value: object) -> bool:
    """Whether `value` is a number from 0 to 100, as the contract's `website_rating` is: not a
    bool, and not NaN, which no comparison holds for."""
    return isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value <= 100


class StepUnavailable(Exception):
    """A step a check cannot do without did not answer. `kind` is how: `timeout`, `error` or
    `busy`. The service counts the failed attempt under the post's id (table 4.10), which the
    pipeline does not know."""

    def __init__(self, kind: str = "error"):
        super().__init__(kind)
        self.kind = kind


class ScoreUnavailable(StepUnavailable):
    """The model failed on the post (an error, a result that breaks the interface, or its own N
    running out): a check cannot end without a score."""


class ModelBusy(StepUnavailable):
    """N ran out for a prediction that had to wait for the place of inference (4.2.4): the model
    did not have its N, so this says nothing about the post and is not the model's failure."""


class GateUnavailable(StepUnavailable):
    """The relevance gate failed or ran over its limit: no result can be given (table 4.9)."""


class DeadlinePassed(Exception):
    """The request's limit T passed during a step (4.2.1)."""


class ExplanationBusy(Exception):
    """Another explanation is being worked out on this instance (B.12: one at a time)."""


class ExplanationFailed(Exception):
    """The explanation failed, ran over the time limit, or broke the interface (B.6)."""


# B.11: at most 10 words, at most 5 in each direction.
MAX_WORDS = 10
MAX_WORDS_A_SIDE = 5


def _capped(seconds: float, deadline: Deadline | None) -> float:
    return seconds if deadline is None else deadline.cap(seconds)


def _missed(error: Exception, deadline: Deadline | None, cut: bool) -> None:
    """A wait that ran out because T passed is the request's limit, not the step's failure. `cut`
    says the step waited under what was left of T, shorter than its own limit: such a wait running
    out is T running out, whatever the clock reads a moment later (a coarse clock can still read
    a few milliseconds before T then, and the timeout would be taken for the step's own)."""
    if isinstance(error, StepTimeout) and deadline is not None and (cut or deadline.passed()):
        raise DeadlinePassed() from error


@dataclass
class Pipeline:
    reader: Reader = field(default_factory=StubReader)
    gate: Gate = field(default_factory=StubGate)
    fact_checks: FactChecks = field(default_factory=StubFactChecks)
    # UC-09, table 4.9: a recheck's lookup, which asks the API without reading the module's cache;
    # None when a recheck searches as a first check does.
    rechecks: FactChecks | None = None
    machine: MachineScorer = field(default_factory=StubMachine)
    crowd: Crowd = field(default_factory=CrowdModule)
    settings: Settings = field(default_factory=Settings)
    metrics: Metrics = field(default_factory=Metrics)
    budgets: Budgets = field(default_factory=Budgets)
    # 4.2.4, B.12: one inference at a time, shared by the prediction and the explanation.
    inference: Inference = field(default_factory=Inference)
    # B.12: one explanation at a time on an instance.
    _explaining: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def read(self, request: CheckRequest, deadline: Deadline | None = None) -> ReadPost:
        """Step 1 of table 4.9: pasted text as it is, or the link through oEmbed under N seconds.
        Raises Unreadable with the reader's reason (private, deleted: normal results, not
        failures), or `unavailable` when X did not answer in time or failed, which says nothing
        about the post. What the check does with the page text is the service's to decide.
        """
        if request.text is not None:
            return ReadPost("text", "pasted", None, None, None, request.text.strip())
        started = time.monotonic()
        own = self.settings.external_timeout_s
        limit = _capped(own, deadline)
        try:
            read = self.budgets.run("reader", lambda: self.reader.read(request.url), limit)
        except StepFailed as error:
            if answered(error):
                record_call("oembed", started)
                raise Unreadable(error.cause.reason) from error
            record_call("oembed", started, "error")
            self.metrics.event("external_failure", dependency="oembed", kind="error")
        except StepTimeout as error:
            record_call("oembed", started, "timeout")
            _missed(error, deadline, limit < own)
            self.metrics.event("external_failure", dependency="oembed", kind="timeout")
        else:
            record_call("oembed", started)
            return read
        raise Unreadable("unavailable")

    def run(
        self,
        post: ReadPost,
        author: AuthorRecord | None,
        override_gate: bool,
        deadline: Deadline | None = None,
        now: datetime | None = None,
    ) -> Outcome:
        """The gate, then the lookup and the machine score. Raises GateUnavailable when the gate
        does not answer, ScoreUnavailable when the model fails on the post, ModelBusy when its
        prediction was cut by N after waiting for other inferences, and DeadlinePassed when T passed
        during a step. `now` is the service's clock: the time of the search, kept as
        `last_searched_at`.
        """
        if deadline is not None and deadline.passed():
            raise DeadlinePassed()
        gate = self._gate(post.text, deadline)
        overridden = gate.status != "pass" and override_gate
        if gate.status != "pass" and not overridden:
            return Outcome(gate)
        if deadline is not None and deadline.passed():
            raise DeadlinePassed()

        # The lookup and the model run side by side, so step 5 takes the longer of the two
        # (4.2.4): one limit of N seconds, taken once before both start. The time a prediction
        # waits for the place of inference is inside it.
        own = self.settings.external_timeout_s
        both = Deadline(_capped(own, deadline))
        cut = both.seconds < own
        # The lookup's duration counts from here: it starts with the model and is waited for
        # after it, so it is at most the longer of the two.
        lookup_started = time.monotonic()
        facts_future = self.budgets.submit(lambda: self._fact_check(post))
        ticket = self.inference.ticket()
        machine_future = self.budgets.submit(lambda: self._machine(post, author, ticket))
        try:
            machine = self.budgets.wait("machine", machine_future, both.left())
        except (StepTimeout, StepFailed) as error:
            # Before T is looked at: a prediction nobody waits for any more leaves the queue,
            # whichever limit cut it.
            queued = self.inference.abandon(ticket)
            _missed(error, deadline, cut)
            # A score cannot be missing: the check fails and the client tries again. Its reasons
            # come with it, so they cannot fail on their own (4.1.5). Time spent in the queue is
            # the load's and says nothing about the post; an error of the model always does.
            if queued and isinstance(error, StepTimeout):
                raise ModelBusy("busy") from error
            raise ScoreUnavailable(failure_kind(error)) from error

        try:
            found = self.budgets.wait("fact_checks", facts_future, both.left())
            record_call("fact_check_tools", lookup_started)
            fact_check = self._searched(found, now)
        except (StepTimeout, StepFailed) as error:
            record_call("fact_check_tools", lookup_started, failure_kind(error))
            _missed(error, deadline, cut)
            # Only the fact-check evidence is lost: the post keeps its blended score and is searched
            # again tomorrow. The service counts the degraded check once it is stored.
            self._lookup_failed(error)
            fact_check = not_searched()
        return Outcome(gate, machine, fact_check)

    def lookup(self, post: ReadPost, now: datetime | None = None) -> FactCheckResult:
        """A recheck's search (UC-09) under its budget, through `rechecks` when there is one:
        always a record, with `searched` False when the lookup failed, ran over its limit or broke
        the record's rules (each counted)."""
        started = time.monotonic()
        lookups = self.fact_checks if self.rechecks is None else self.rechecks
        try:
            found = self.budgets.run(
                "fact_checks",
                lambda: self._fact_check(post, lookups),
                self.settings.external_timeout_s,
            )
        except (StepTimeout, StepFailed) as error:
            record_call("fact_check_tools", started, failure_kind(error))
            self._lookup_failed(error)
            return not_searched()
        record_call("fact_check_tools", started)
        return self._searched(found, now)

    def _fact_check(
        self, post: ReadPost, lookups: FactChecks | None = None
    ) -> FactCheckResult | None:
        """Step 5a: the module's lookup, held to the record's rules (check_fact_check) inside the
        worker, so that a broken result fails as an error of the lookup does."""
        found = (self.fact_checks if lookups is None else lookups).lookup(post)
        if found is not None:
            check_fact_check(found)
        return found

    @staticmethod
    def _searched(found: FactCheckResult | None, now: datetime | None) -> FactCheckResult:
        """The record of a search that answered: the module's result, or nothing found, with the
        time of the search from the service's clock."""
        searched_at = iso(now or datetime.now(UTC))
        if found is None:
            return nothing_found(searched_at)
        return replace(found, searched=True, last_searched_at=searched_at)

    def _lookup_failed(self, error: Exception) -> None:
        self.metrics.event(
            "external_failure", dependency="fact_check_tools", kind=failure_kind(error)
        )

    def explain(self, text: str) -> WordExplanation | None:
        """The words of `text` that moved its content score most (B.6), under the end-to-end limit
        T of a public route (Settings.public_timeout_s, B.11). None when the module offers no word
        details (NotImplementedError).

        One explanation at a time on an instance (B.12): a second caller gets ExplanationBusy at
        once. The explanation shares the one place of inference with the prediction (4.2.4):
        `before_batch`, which the module calls before each batch, lets every waiting prediction go
        first, then raises once T has passed; the wait itself is capped at T as a backstop. A
        failure, the time limit, or a result that breaks the interface (another text's hash,
        another model version, more than 10 words or 5 a side, a weight outside 0 to 1) is
        ExplanationFailed. Each failure is counted.
        """
        if not self._explaining.acquire(blocking=False):
            self.metrics.event("explanation_failed", kind="busy")
            raise ExplanationBusy()
        limit = self.settings.public_timeout_s
        deadline = Deadline(limit)

        def before_batch() -> None:
            # B.12: the place of the one inference is given up before each batch, every waiting
            # prediction runs first, and only then is the time limit looked at.
            self.inference.let_predictions_go()
            if deadline.passed():
                raise StepTimeout("explanation", limit)

        def work() -> WordExplanation:
            # The lock is held until the module returns, even after the wait gave up on it.
            try:
                with self.inference.explanation():
                    return self.machine.explain_words(text, before_batch)
            finally:
                self._explaining.release()

        try:
            future = self.budgets.submit(work)
        except BaseException:
            self._explaining.release()
            raise
        try:
            explanation = self.budgets.wait("explanation", future, limit)
        except StepFailed as error:
            if isinstance(error.cause, NotImplementedError):
                return None
            kind = "timeout" if isinstance(error.cause, StepTimeout) else "error"
            self.metrics.event("explanation_failed", kind=kind)
            raise ExplanationFailed() from error
        except StepTimeout as error:
            self.metrics.event("explanation_failed", kind="timeout")
            raise ExplanationFailed() from error
        try:
            self._valid_explanation(explanation, text)
        except ValueError as error:
            self.metrics.event("explanation_failed", kind="invalid")
            raise ExplanationFailed() from error
        return explanation

    def _valid_explanation(self, explanation: WordExplanation, text: str) -> None:
        if explanation.text_sha256 != text_hash(text):
            raise ValueError("the explanation's text_sha256 is not the post text's")
        if explanation.model_version != self.settings.model_version:
            raise ValueError("the explanation's model_version is not the running model's")
        words = explanation.words
        sides = [w.direction for w in words]
        if (
            len(words) > MAX_WORDS
            or not set(sides) <= {"real", "fake"}
            or max(sides.count("real"), sides.count("fake"), 0) > MAX_WORDS_A_SIDE
            or any(not w.word or not 0 <= w.weight <= 1 for w in words)
        ):
            raise ValueError("the explanation's words break B.11's limits")

    def _gate(self, text: str, deadline: Deadline | None) -> GateResult:
        """The relevance gate under its limit, 1.0 s (table 4.9). A miss is GateUnavailable, never
        a pass: a pass would store a result no gate judged, marked overridden for every visitor,
        though nobody chose "Check anyway".
        """
        own = self.settings.gate_timeout_s
        limit = _capped(own, deadline)
        try:
            return self.budgets.run("gate", lambda: self.gate.check(text), limit)
        except (StepTimeout, StepFailed) as error:
            _missed(error, deadline, limit < own)
            raise GateUnavailable(failure_kind(error)) from error

    def _machine(
        self, read: ReadPost, author: AuthorRecord | None, ticket: Ticket
    ) -> MachineResult:
        """Step 5b: the machine score, unless the ticket was abandoned before its turn.

        A result that breaks the interface counts as a failed score, so that nothing is stored
        that the API could not return: the hash of a text other than the post's (objective O3,
        4.1.5); a factor the contract cannot carry, a factor twice, or more items than factors; a
        website item without a website rating, or a rating without its item, or one that is not
        a number from 0 to 100 (B.1). Reasons that cannot share M − 50 fail the check too, when
        the service turns them into whole points (B.9).
        """
        # Inside the worker thread, held until the module returns, also after the wait for it
        # gave up (4.2.4: a timeout limits the wait, not the work).
        with self.inference.prediction(ticket):
            machine = self.machine.score(read, author)
        if machine.text_sha256 != text_hash(read.text):
            raise ValueError("the machine score's text_sha256 is not the post text's")
        factors = [item.factor for item in machine.items]
        if (
            len(factors) > len(FACTORS)
            or len(set(factors)) < len(factors)
            or not set(factors) <= set(FACTORS)
        ):
            raise ValueError(f"reasons with the factors {factors}: at most one each of {FACTORS}")
        rating = machine.website_rating
        if (rating is not None) != ("website" in factors):
            raise ValueError(
                f"a website rating of {rating!r} with the factors {factors}: a result has a "
                "website item exactly when it has a website rating"
            )
        if rating is not None and not _is_rating(rating):
            raise ValueError(f"the website rating {rating!r} is not a number from 0 to 100")
        return machine
