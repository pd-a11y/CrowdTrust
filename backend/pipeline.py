"""The steps of a new check, as seams. Each step has a stub that a module replaces with its own
class.

The service calls every step under a time budget (budget.py, settings.py): a step that runs over it
is treated as
failed and the check degrades as table 4.9 of the system design says. A module's own deadline should
be shorter
than its budget, so that the budget is the backstop, not the rule.
"""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ReadPost:
    source: str
    read_via: str
    url: str | None
    author_handle: str | None
    posted_at: str | None
    text: str


class Unreadable(Exception):
    """The post cannot be read: `private` or `deleted` are normal results; `unavailable` is X not
    answering.
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class GateResult:
    status: str
    reason: str | None


@dataclass
class MachineResult:
    """M, C and S (FR-MS-1 to FR-MS-3). The reasons behind M come from the explainer, within its own
    budget.
    """

    m: int
    c: int
    s: int | None
    author: dict | None
    website_rating: float | None


class Reader(Protocol):
    """F3, factcheck/: an X post through oEmbed. Budget: N seconds (external)."""

    def read(self, url: str) -> ReadPost: ...


class Gate(Protocol):
    """F4, factcheck/: the relevance gate. Budget: the gate's own, shorter than N."""

    def check(self, text: str) -> GateResult: ...


class FactChecks(Protocol):
    """F4, factcheck/: the Google Fact Check Tools lookup. Budget: N seconds (external)."""

    def lookup(self, post: ReadPost) -> dict | None: ...


class MachineScorer(Protocol):
    """F5, ml/: the calibrated machine score. Budget: N seconds; a miss fails the check (a score
    cannot
    be missing).
    """

    def score(self, post: ReadPost) -> MachineResult: ...


class Explainer(Protocol):
    """F9, ml/: SHAP, the source and content items that add up to M minus 50 (FR-MS-5).

    Budget: the explanation's own within the request; past it the score goes out first and the items
    fill in later.
    """

    def explain(self, post: ReadPost, machine: MachineResult) -> list[dict]: ...


class StubReader:
    """The stub finds no link readable, so the extension's page_text is used."""

    def read(self, url: str) -> ReadPost:
        raise Unreadable("private")


class StubGate:
    def check(self, text: str) -> GateResult:
        return GateResult("pass", None)


class StubFactChecks:
    def lookup(self, post: ReadPost) -> dict | None:
        return None


class StubMachine:
    def score(self, post: ReadPost) -> MachineResult:
        return MachineResult(m=50, c=50, s=None, author=None, website_rating=None)


class StubExplainer:
    def explain(self, post: ReadPost, machine: MachineResult) -> list[dict]:
        return [
            {"factor": "content", "effect": 0, "label": "The content model is not connected yet."}
        ]


@dataclass
class Pipeline:
    reader: Reader = field(default_factory=StubReader)
    gate: Gate = field(default_factory=StubGate)
    fact_checks: FactChecks = field(default_factory=StubFactChecks)
    machine: MachineScorer = field(default_factory=StubMachine)
    explainer: Explainer = field(default_factory=StubExplainer)
