"""Pipeline (figure 4.4): holds one of each of the five interfaces and runs the steps of a new
check, each under its time limit (4.2.3); a step that misses it degrades as table 4.9 says.

`read` is step 1 (oEmbed, else the page text, else Unreadable); `run` is the gate, then the
fact-check lookup and the machine score side by side (4.2.4); `lookup` is a recheck's search.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from ..metrics import Metrics
from ..settings import Settings
from .budget import Budgets, StepFailed, StepTimeout
from .crowd_module import CrowdModule
from .interfaces import (
    FACTORS,
    AuthorRecord,
    CheckRequest,
    Crowd,
    FactChecks,
    Gate,
    GateResult,
    MachineResult,
    MachineScorer,
    Reader,
    ReadPost,
    Unreadable,
    text_hash,
)
from .stubs import StubFactChecks, StubGate, StubMachine, StubReader


def failure_kind(error: Exception) -> str:
    return "timeout" if isinstance(error, StepTimeout) else "error"


@dataclass
class Outcome:
    """What `run` found (figure 4.4: {gate, machine?, fact_check?})."""

    gate: GateResult
    # The gate did not answer: counted as pass, and the result is marked overridden.
    gate_failed: bool = False
    # None when the gate stopped the check.
    machine: MachineResult | None = None
    fact_check: dict | None = None
    searched: bool = False


class ScoreUnavailable(Exception):
    """The machine score did not arrive: a check cannot end without one."""


@dataclass
class Pipeline:
    reader: Reader = field(default_factory=StubReader)
    gate: Gate = field(default_factory=StubGate)
    fact_checks: FactChecks = field(default_factory=StubFactChecks)
    machine: MachineScorer = field(default_factory=StubMachine)
    crowd: Crowd = field(default_factory=CrowdModule)
    settings: Settings = field(default_factory=Settings)
    metrics: Metrics = field(default_factory=Metrics)
    budgets: Budgets = field(default_factory=Budgets)

    def read(self, request: CheckRequest) -> ReadPost:
        """Step 1 of table 4.9: oEmbed under N seconds; a miss is `unavailable`, which says nothing
        about the post.
        """
        if request.text is not None:
            return ReadPost("text", "pasted", None, None, None, request.text.strip())
        try:
            return self.budgets.run(
                "reader",
                lambda: self.reader.read(request.url),
                self.settings.external_timeout_s,
            )
        except StepFailed as error:
            if isinstance(error.cause, Unreadable):
                reason = error.cause.reason  # private or deleted: a normal result, not a failure
            else:
                reason = "unavailable"
                self.metrics.event("external_failure", dependency="oembed", kind="error")
        except StepTimeout:
            reason = "unavailable"
            self.metrics.event("external_failure", dependency="oembed", kind="timeout")
        if request.page_text:
            return ReadPost("x", "page_text", request.url, None, None, request.page_text.strip())
        raise Unreadable(reason)

    def run(
        self,
        post: ReadPost,
        author: AuthorRecord | None,
        override_gate: bool,
        on_stage: Callable[[str], None] | None = None,
    ) -> Outcome:
        """The gate, then the lookup and the machine score; `on_stage(stage)` is called as each
        stage starts, for the client polling the check (FR-CL-6). Raises ScoreUnavailable when the
        machine score does not arrive.
        """
        if on_stage:
            on_stage("checking_claim")
        gate, gate_failed = self._gate(post.text)
        overridden = gate.status != "pass" and override_gate
        if gate.status != "pass" and not overridden:
            return Outcome(gate, gate_failed)

        # The lookup and the model run side by side, so step 5 takes the longer of the two (4.2.4).
        if on_stage:
            on_stage("scoring")
        facts_future = self.budgets.submit(lambda: self.fact_checks.lookup(post))
        machine_future = self.budgets.submit(lambda: self._machine(post, author))
        try:
            machine = self.budgets.wait("machine", machine_future, self.settings.external_timeout_s)
        except (StepTimeout, StepFailed) as error:
            # A score cannot be missing: the check fails and the client tries again. Its reasons
            # come with it, so they cannot fail on their own (4.1.5).
            self.metrics.event("check_failed", step="machine", kind=failure_kind(error))
            raise ScoreUnavailable() from error

        try:
            found = self.budgets.wait("fact_checks", facts_future, self.settings.external_timeout_s)
            searched = True
        except (StepTimeout, StepFailed) as error:
            # Only the fact-check evidence is lost: the post keeps its blended score and is searched
            # again tomorrow.
            found, searched = None, False
            self.metrics.event(
                "external_failure", dependency="fact_check_tools", kind=failure_kind(error)
            )
            self.metrics.event("degraded_check", kind="searched_false")
        return Outcome(gate, gate_failed, machine, found, searched)

    def lookup(self, post: ReadPost) -> dict | None:
        """A recheck's search (UC-09) under its budget. A miss is counted, then raised again as
        StepTimeout or StepFailed.
        """
        try:
            return self.budgets.run(
                "fact_checks",
                lambda: self.fact_checks.lookup(post),
                self.settings.external_timeout_s,
            )
        except (StepTimeout, StepFailed) as error:
            self.metrics.event(
                "external_failure", dependency="fact_check_tools", kind=failure_kind(error)
            )
            raise

    def _gate(self, text: str) -> tuple[GateResult, bool]:
        """The relevance gate under its budget; a miss counts as pass, and the result is marked
        overridden.
        """
        try:
            result = self.budgets.run(
                "gate", lambda: self.gate.check(text), self.settings.gate_timeout_s
            )
            return result, False
        except (StepTimeout, StepFailed) as error:
            self.metrics.event("degraded_check", kind="gate_failed", cause=failure_kind(error))
            return GateResult("pass", None), True

    def _machine(self, read: ReadPost, author: AuthorRecord | None) -> MachineResult:
        """Step 5b: the machine score.

        A result that breaks the interface counts as a failed score, so that nothing is stored
        that the API could not return: the hash of a text other than the post's (objective O3,
        4.1.5); a factor the contract cannot carry, a factor twice, or more items than factors.
        Reasons that cannot share M − 50 fail the check too, when the service turns them into
        whole points (B.9).
        """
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
        return machine
