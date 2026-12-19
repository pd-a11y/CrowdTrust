"""The steps of a new check, as seams (figure 4.4, the pipeline layer's interfaces), and the records
they exchange. Each step has a stub (stubs.py) that a module replaces with its own class.

The pipeline (pipeline.py) calls every step under a time budget (budget.py, settings.py): a step
that runs over it is treated as failed and the check degrades as table 4.9 of the system design
says. A module's own deadline should be shorter than its budget, so that the budget is the
backstop, not the rule.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol, get_args

from ..adapters.store import CacheEntry

# The factors of the machine's reasons that the contract's ReasonItem (since API v1.13) can carry:
# the source, the website when its rating is included, and the content (4.1.5.4); the crowd's item
# is the service's. Their order is the order of the reasons' lines (4.1.6.2) and the fixed order in
# which equal fractional parts are served (B.9). B.10's item of its own, for the difference when
# exactly 50 cannot be reached, has no factor here: the reference content score C0 makes the
# reference input give exactly 50, and a model that could not reach it would change the contract
# first.
Factor = Literal["source", "website", "content"]
FACTORS: tuple[Factor, ...] = get_args(Factor)


def text_hash(text: str) -> str:
    """The hex SHA-256 of a text's UTF-8 bytes: the `text_sha256` of MachineResult and
    WordExplanation."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CheckRequest:
    """The request of POST /checks as a plain record, with the defaults of its API model: a link
    (with the page text the extension read, if any) or a pasted text."""

    url: str | None = None
    text: str | None = None
    page_text: str | None = None
    override_gate: bool = False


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


@dataclass(frozen=True)
class FactCheckResult:
    """What a fact-check search found for a post (figure 4.4, B.10), with the contract's
    `claim_text` beside the figure's fields.

    - `found`: a fact-check of the post's claim was found; `applies`: its verdict sets the Trust
      Index: the post supports the claim (FR-FC-2) and the rating is in the table (FR-FC-3). A
      module may hold every verdict back, as the fact-check module does until its evaluation
      sample sets the threshold (VERDICTS, 4.2.3.6).
    - `stance`: supports, refutes or unclear, how the post stands to the claim reviewed.
    - `claim_hash`: the module's hash of the claim reviewed (`claim_text`); the same hash of the
      text searched keys its cache `factcheck_cache` (figure 4.3). The service keeps it on the
      post to mark a verdict it has settled (I7) and a match corrected as wrong (4.2.5), so a
      found result must carry it.
    - `claim_text`, `rating_text`, `publisher`, `review_url`: the claim reviewed, the rating as
      the publisher wrote it, who published it and where.
    - `mapped_score`: the rating through the rating table, 10, 25, 50, 75 or 90, or None for a
      rating outside the table.
    - `review_date`: YYYY-MM-DD, the fact-check's own publication date (ClaimReview reviewDate,
      C.6), or None when it has none: the votes cast before it are the ones settled.
    - `searched`: False when the search failed or ran over its limit (4.1.3, table 4.9: "not
      searched"); `last_searched_at`: when the search ran, set by the pipeline from the
      service's clock, None when it was not searched.
    """

    found: bool
    applies: bool
    stance: str | None
    claim_hash: str | None
    claim_text: str | None
    rating_text: str | None
    mapped_score: int | None
    publisher: str | None
    review_url: str | None
    review_date: str | None
    searched: bool = True
    last_searched_at: str | None = None


# The five scores of the rating table (B.10); a rating outside it maps to None.
MAPPED_SCORES = (10, 25, 50, 75, 90)
# How a post can stand to the claim reviewed (B.10); a verdict applies only to one that supports
# it (FR-FC-2).
STANCES = ("supports", "refutes", "unclear")


@dataclass
class AuthorRecord:
    """The author's record as the contract has it (AuthorRecord in openapi.yaml), built by the
    service from the record it reads by key (B.10).

    `reputation` is the Beta reputation of the counts (crowd.reputation), 0 to 1, or None when the
    author asked for the record to be removed (NFR-PR-4). `true_count` and `false_count` count the
    author's posts that fact-checks rated true and false (FR-MS-6).
    """

    handle: str
    reputation: float | None
    true_count: int
    false_count: int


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
    `s` is the source score, from the author's reputation and, when the post has a website rating,
    that rating too (3.6.1, B.1), so a rating moves S as well as M (FR-MS-2). It is None when the
    post has no author and for a removed author (see `MachineScorer.score`). `author` is
    the record the module was given, returned as given: the post shows the service's own copy, so
    a module never computes a reputation.

    `website_rating` is the rating, 0 to 100, of the website of the organisation behind the
    author's account, from the module's table of organisation accounts (B.1); the service keeps it
    as given. It is None when the post has no author, when the table does not list the author, and
    when the author's record was removed (see `MachineScorer.score`).

    `items` are the reasons behind M, at most one for each factor in FACTORS (content alone for
    pasted text), with a website item exactly when `website_rating` is not None, and add up to `m`
    minus 50 before rounding, the reference input giving exactly 50 (4.1.5). A result with any
    other factor, one factor twice, a website item without a website rating or a rating without
    its item, or a rating outside 0 to 100 fails the check: the API could not return it.

    `text_sha256` is the hex SHA-256 of `post.text` exactly as it was passed in, in UTF-8
    (`text_hash`), before any cleaning or truncation in the module. The service checks it against
    the text it stores (objective O3, 4.1.5) and keeps it with the post, so that a word-level
    explanation can be matched to the text that was scored.
    """

    m: float
    c: float
    s: float | None
    website_rating: float | None
    author: AuthorRecord | None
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

    def lookup(self, post: ReadPost) -> FactCheckResult | None:
        """What a search for the post's claim found, or None when it found nothing. The module
        leaves `searched` and `last_searched_at` at their defaults: the pipeline sets them."""
        ...


class FactCheckCache(Protocol):
    """The store's port for the fact-check module's cache, `factcheck_cache` (figure 4.3,
    FR-FC-4): the module decides what it caches and for how long, the service only offers the
    two methods. The composition root hands the store to the module where it constructs it; the
    stub takes none."""

    def get_cache(self, claim_hash: str) -> CacheEntry | None: ...
    def put_cache(self, entry: CacheEntry) -> None: ...


class MachineScorer(Protocol):
    """F5, ml/: the calibrated machine score with its factor-level reasons, in one step (4.1.5),
    and beside it the word-level explanation of a post's text (B.11).

    Budget of `score`: N seconds; a miss fails the check (a score cannot be missing). The reasons
    come with the score, so they have no failure of their own. `explain_words` is never called
    during a check.
    """

    def score(self, post: ReadPost, author: AuthorRecord | None) -> MachineResult:
        """M, C and S for `post`, with the reasons behind M and the hash of the text scored.

        Plain data in and out: no database or network access, and an exception on failure.

        The service reads the author's record by key and passes it in as the contract's
        AuthorRecord, reputation included (B.10). `author` is None when the post has no author:
        pasted text, and an X post read from its page text. An author without a record yet comes
        with zero counts and the prior's reputation, 0.5, which is the source factor's reference
        value.

        A removed author (UC-12) comes with `reputation` None and zero counts, and is not scored
        (NFR-PR-4): the module scores the post with the author at the reference value, as it
        scores pasted text, and returns `s` None, no website rating, and a source item of 0 whose
        label says the record was removed at the author's request (state 09e).

        The website rating (B.1) is looked up by the author's handle in a table of organisation
        accounts: the rating of the website, by its domain, of the organisation behind the
        account. The table is the module's own, handed to it when the service is assembled, as
        the model weights are, and never passed to `score` (4.1.5.7); which inputs make up a
        rating is the Machine Score Lead's to decide (table B-1). The links in the post are not
        used, since a t.co short link would need expanding (4.2.3). With a rating, the website is
        a third factor of the combining function: the result has `website_rating` and a website
        item, whose label names the website's domain, and the effects are the exact Shapley
        values of the three factors (4.1.5.4). A post without an author, by an author the table
        does not list, or by a removed author has no website factor: `website_rating` is None and
        there is no website item.
        """
        ...

    def explain_words(
        self, text: str, before_batch: Callable[[], None] | None = None
    ) -> WordExplanation:
        """The words of `text` that moved its content score most, for
        `GET /posts/{post_id}/explanation` (B.6).

        Word details are an optional feature beyond the requirements (4.1.5, B.11): a module that
        offers none raises NotImplementedError, which the service answers with status
        `unavailable`, writing nothing; any other exception is a failure, which the
        route answers with 503 and retry_after (B.6).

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


class Crowd(Protocol):
    """F6, F7, crowd/: the blend of M with the votes and the Beta reputation (figure 4.4). No
    state: plain data in and out."""

    def blend(self, m: float, votes: list[tuple[float, str]], k: int) -> dict:
        """crowd.blend.blend: the Trust Index of M blended with the (weight, choice) votes, and
        the crowd's weight, n_eff, real share and weight level."""
        ...

    def reputation(self, r: int, s: int) -> float:
        """crowd.reputation.reputation: the Beta reputation (r + 1) / (r + s + 2)."""
        ...

    def is_new(self, r: int, s: int) -> bool:
        """FR-VT-3, C.2: an account is new while no fact-check has settled one of its votes
        (r = s = 0), however long ago it registered."""
        ...

    def vote_weight(self, r: int, s: int, cap: float) -> float:
        """FR-VT-3: the weight of a vote from an account with these counts: its reputation, at
        most cap x (r + 1), so the limit rises by `cap` with each right vote."""
        ...

    def verdict(self, mapped_score: int | None) -> str | None:
        """crowd.reputation.verdict_from_score: a fact-check's mapped score as real, fake or
        None."""
        ...

    def settle(
        self, votes: list[tuple[str, str, str]], verdict: str, published: str
    ) -> tuple[list[str], list[str]]:
        """crowd.reputation.judge_votes: the voters (uid, choice, cast_at) who matched the verdict
        and those who did not, counting only votes cast before it was published."""
        ...

    def author_after(self, true_count: int, false_count: int, verdict: str) -> tuple[int, int]:
        """crowd.reputation.update_author: the author's counts after a verdict on one of their
        posts."""
        ...
