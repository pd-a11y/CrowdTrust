"""The steps of a new check, as seams. Each step has a stub that a module replaces with its own
class.

The service calls every step under a time budget (budget.py, settings.py): a step that runs over it
is treated as failed and the check degrades as table 4.9 of the system design says. A module's own
deadline should be shorter than its budget, so that the budget is the backstop, not the rule.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

from .store import AuthorRecord

# The factors of the machine's reasons (4.1.5): the source and the content, and the website when
# its rating is included (B.9). The contract's ReasonItem (API v1.4) names source and content, and
# the crowd, which the service adds; a website item, and the separate item that B.10 adds when the
# reference input cannot give exactly 50, need a factor in the contract before a module returns
# them.
Factor = Literal["source", "content", "website"]


def text_hash(text: str) -> str:
    """The hex SHA-256 of a text's UTF-8 bytes: the `text_sha256` of MachineResult and
    WordExplanation."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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
class ReasonItem:
    """One factor's effect on M in points, unrounded: its exact Shapley value in the function that
    combines the factors (4.1.5). `label` is one English sentence.
    """

    factor: Factor
    effect: float
    label: str


@dataclass
class MachineResult:
    """M, C and S (FR-MS-1 to FR-MS-3), with the reasons behind M and the hash of the text scored.

    `m`, `c` and `s` are 0 to 100 and may be unrounded: the service rounds them half up for the
    record and the API, and splits M's rounding among the items (B.9), so a module never rounds.
    `s` is None for pasted text and for a removed author (see `MachineScorer.score`). `author` is
    the contract's AuthorRecord (handle, reputation, true_count, false_count), None for pasted
    text.

    `items` are the reasons behind M, one per factor the post has (content alone for pasted text),
    and add up to `m` minus 50 before rounding: the reference input gives exactly 50, or, when it
    cannot, the difference is an item of its own (B.10). At most four, so that with the crowd's
    there are at most five (FR-MS-5).

    `text_sha256` is the hex SHA-256 of `post.text` exactly as it was passed in, in UTF-8
    (`text_hash`), before any cleaning or truncation in the module. The service checks it against
    the text it stores (objective O3, 4.1.5) and keeps it with the post, so that a word-level
    explanation can be matched to the text that was scored.
    """

    m: float
    c: float
    s: float | None
    website_rating: float | None
    author: dict | None
    items: list[ReasonItem]
    text_sha256: str


@dataclass
class WordWeight:
    """A word of the post text, the side it pushes the content score towards, and how hard."""

    word: str
    direction: Literal["real", "fake"]
    # Relative to the other words, 0 to 1: not points, so it never adds up with the reasons.
    weight: float


@dataclass
class WordExplanation:
    """The word-level explanation of a post's text (B.11)."""

    words: list[WordWeight]
    model_version: str
    text_sha256: str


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
    """F5, ml/: the calibrated machine score and its factor-level reasons, in one step (4.1.5).

    Budget: N seconds; a miss fails the check (a score cannot be missing). The reasons come with
    the score, so they have no failure of their own. The word-level explanation is the optional
    `explain_words` of WordExplainer, below.
    """

    def score(self, post: ReadPost, author: AuthorRecord | None) -> MachineResult:
        """M, C and S for `post`, with the reasons behind M and the hash of the text scored.

        Plain data in and out: no database or network access, and an exception on failure.

        The service reads the author's record by key and passes it in (B.10). `author` is None
        when the post has no author: pasted text, and an X post read from its page text. An
        author without a record yet comes with zero counts, the prior, which is the source
        factor's reference value. `true_count` and `false_count` count the author's posts that
        fact-checks rated true and false (FR-MS-6); `right` and `wrong` repeat them.

        A removed author (`removed`, UC-12) comes with zero counts and is not scored (NFR-PR-4):
        the module scores the post with the author at the reference value, as it scores pasted
        text, and returns `s` None, `author` with `reputation` None and zero counts, and a source
        item of 0 whose label says the record was removed at the author's request (state 09e).
        """
        ...


@runtime_checkable
class WordExplainer(MachineScorer, Protocol):
    """A MachineScorer with the optional `explain_words` (B.11, B.12): which words of a post's
    text moved its content score, for `GET /posts/{post_id}/explanation` (B.6).

    The method is optional, so it has a Protocol of its own: a scorer without it is still a
    MachineScorer, and the service asks `isinstance(machine, WordExplainer)` before it offers a
    word-level explanation. A module without one needs no stub, and "not offered" never looks
    like a failure.
    """

    def explain_words(
        self, text: str, before_batch: Callable[[], None] | None = None
    ) -> WordExplanation:
        """The words of `text` that moved its content score most.

        The same rules as `score`: plain data in and out, no database or network access, and an
        exception on failure. `text` is the stored text that was scored (at most 5,000
        characters), so `text_sha256` equals the one `score` returned for that post. It is
        cleaned and tokenised as for scoring, and what the content model does not read (past its
        maximum sequence length) is not explained. At most 10 words, at most 5 in each direction
        (real or fake: the side the word pushes the content score towards), each with a weight
        relative to the others, 0 to 1, not points. `model_version` names the weights, as a
        score's does.

        At most 500 model evaluations, in batches of 100 (SHAP's Partition explainer, masking by
        word; the settings are ml/'s). `before_batch`, when given, is called before each batch,
        the first included. It may block, while a waiting check runs first (the inference
        semaphore, 4.2.4), and it may raise, once the time limit T = 15 s has passed: its
        exception propagates and the explanation stops at once. If calling it between batches is
        not workable, tell the Extension and Backend Lead: the fallback is for the service to hold
        the inference lock for the whole call (B.12).
        """
        ...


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
    """M = 50 with one content reason of 0; no words, after one call of `before_batch`."""

    def score(self, post: ReadPost, author: AuthorRecord | None) -> MachineResult:
        return MachineResult(
            m=50,
            c=50,
            s=None,
            website_rating=None,
            author=None,
            items=[ReasonItem("content", 0, "The content model is not connected yet.")],
            text_sha256=text_hash(post.text),
        )

    def explain_words(
        self, text: str, before_batch: Callable[[], None] | None = None
    ) -> WordExplanation:
        if before_batch is not None:
            before_batch()
        # stub-0 is the skeleton's model version, the default of Settings.model_version.
        return WordExplanation(words=[], model_version="stub-0", text_sha256=text_hash(text))


@dataclass
class Pipeline:
    reader: Reader = field(default_factory=StubReader)
    gate: Gate = field(default_factory=StubGate)
    fact_checks: FactChecks = field(default_factory=StubFactChecks)
    machine: MachineScorer = field(default_factory=StubMachine)
