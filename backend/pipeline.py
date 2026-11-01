"""The steps of a new check. Each module's lead replaces its stub (README: How a check works)."""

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
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class GateResult:
    status: str
    reason: str | None


@dataclass
class MachineResult:
    """m = 50 + the effects of `items` (source and content), so the reasons add up."""

    m: int
    c: int
    s: int | None
    author: dict | None
    website_rating: float | None
    items: list[dict] = field(default_factory=list)


class Reader(Protocol):
    def read(self, url: str) -> ReadPost: ...


class Gate(Protocol):
    def check(self, text: str) -> GateResult: ...


class FactChecks(Protocol):
    def lookup(self, post: ReadPost) -> dict | None: ...


class MachineScorer(Protocol):
    def score(self, post: ReadPost) -> MachineResult: ...


class StubReader:
    """F3, factcheck/: oEmbed (D3). Until then every link is unreadable, so page_text is used."""

    def read(self, url: str) -> ReadPost:
        raise Unreadable("private")


class StubGate:
    """F4, factcheck/: the relevance gate."""

    def check(self, text: str) -> GateResult:
        return GateResult("pass", None)


class StubFactChecks:
    """F4, factcheck/: Google Fact Check Tools lookup."""

    def lookup(self, post: ReadPost) -> dict | None:
        return None


class StubMachine:
    """F5, ml/: the calibrated machine score."""

    def score(self, post: ReadPost) -> MachineResult:
        items = [
            {"factor": "content", "effect": 0, "label": "The content model is not connected yet."}
        ]
        return MachineResult(m=50, c=50, s=None, author=None, website_rating=None, items=items)


@dataclass
class Pipeline:
    reader: Reader = field(default_factory=StubReader)
    gate: Gate = field(default_factory=StubGate)
    fact_checks: FactChecks = field(default_factory=StubFactChecks)
    machine: MachineScorer = field(default_factory=StubMachine)
