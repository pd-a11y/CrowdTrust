"""Request and response bodies, one class per schema in docs/api/openapi.yaml (API v1.9)."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

Score100 = Field(ge=0, le=100)
Band = Literal["fake", "uncertain", "real"]
Vote = Literal["real", "fake"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CheckRequest(Model):
    url: str | None = None
    text: str | None = Field(default=None, min_length=1, max_length=5000)
    page_text: str | None = Field(default=None, min_length=1, max_length=5000)
    override_gate: bool = False

    @model_validator(mode="after")
    def one_input(self) -> Self:
        if (self.url is None) == (self.text is None):
            raise ValueError("Send exactly one of url or text.")
        if self.page_text is not None and self.url is None:
            raise ValueError("page_text needs url.")
        return self


class VoteRequest(Model):
    vote: Vote


class FeedbackRequest(Model):
    helpful: StrictBool


class ReportRequest(Model):
    option: Literal["different_claim", "broken_link", "other"]
    note: str = Field(default="", max_length=500)


class Error(Model):
    code: Literal[
        "invalid_request",
        "post_unreadable",
        "check_failed",
        "not_found",
        "unauthorized",
        "email_not_verified",
        "consent_required",
        "already_voted",
        "voting_closed",
        "rate_limited",
        "service_unavailable",
        "already_running",
    ]
    message: str
    reason: Literal["private", "deleted", "unsupported_link", "unavailable"] | None = None
    retry_after: int | None = Field(default=None, ge=1)


class Post(Model):
    post_id: str
    source: Literal["x", "text"]
    read_via: Literal["oembed", "page_text", "pasted"]
    url: str | None
    author_handle: str | None
    posted_at: str | None
    first_checked_at: str
    text: str


class Gate(Model):
    status: Literal["pass", "no_claim", "not_english"]
    reason: str | None
    overridden: bool


class Score(Model):
    trust_index: int = Score100
    band: Band
    basis: Literal["fact_check", "blended"]
    blended_index: int = Score100
    blended_band: Band
    updated_at: str
    model_version: str
    params_version: str


class ReasonItem(Model):
    factor: Literal["source", "content", "crowd"]
    effect: int
    label: str


class Reasons(Model):
    baseline: int
    items: list[ReasonItem] = Field(max_length=5)


class AuthorRecord(Model):
    handle: str
    reputation: float | None = Field(ge=0, le=1)
    true_count: int = Field(ge=0)
    false_count: int = Field(ge=0)


class Machine(Model):
    m: int = Score100
    c: int = Score100
    s: int | None = Field(ge=0, le=100)
    author: AuthorRecord | None
    website_rating: float | None = Field(ge=0, le=100)


class FactCheck(Model):
    found: bool
    applies: bool
    stance: Literal["supports", "refutes", "unclear"] | None
    claim_text: str | None
    rating_text: str | None
    mapped_score: Literal[10, 25, 50, 75, 90] | None
    publisher: str | None
    review_url: str | None
    review_date: str | None
    next_recheck_at: str | None
    recheck_until: str | None
    searched: bool
    last_searched_at: str | None


class Crowd(Model):
    weight_level: Literal["low", "medium", "high"]
    low_weight_reason: Literal["no_votes", "few_votes", "split_votes"] | None
    weight: float | None = Field(ge=0, le=1)
    real_share: float | None = Field(ge=0, le=100)
    n_eff: float | None = Field(ge=0)
    real_votes: int | None = Field(ge=0)
    fake_votes: int | None = Field(ge=0)
    user_vote: Vote | None
    can_vote: bool
    cannot_vote_reason: (
        Literal[
            "signed_out",
            "email_not_verified",
            "rate_limited",
            "already_voted",
            "verdict_published",
            "voting_paused",
        ]
        | None
    )
    voting_reopens_on: str | None


class Result(Model):
    post: Post
    gate: Gate
    score: Score | None
    reasons: Reasons | None
    machine: Machine | None
    fact_check: FactCheck | None
    crowd: Crowd | None


class Progress(Model):
    stage: Literal["reading", "checking_claim", "finding_fact_checks", "scoring"]
    typical_seconds: float | None


class Check(Model):
    check_id: str
    post_id: str
    status: Literal["running", "done", "failed"]
    from_cache: bool | None = None
    progress: Progress | None = None
    result: Result | None = None
    error: Error | None = None


class HistoryEntry(Model):
    v: int
    seq: int = Field(ge=1)
    at: str
    day: str
    before: int | None = Field(ge=0, le=100)
    after: int = Score100
    cause: Literal["first_check", "fact_check", "votes", "correction"]
    machine: int = Score100
    prev_hash: str
    entry_hash: str | None
    chain_status: Literal["pending", "on_chain"]
    recorded_at: str | None
    tx_hash: str | None
    explorer_url: str | None


class History(Model):
    post_id: str
    post_key: str
    entries: list[HistoryEntry]


class AuditLeaf(Model):
    # None exactly when `erased`: a removed post's leaf keeps only its place (4.1.8, C.3).
    post_key: str | None
    seq: int = Field(ge=1)
    entry_hash: str
    erased: bool


class AuditDay(Model):
    day: str
    leaves_before: int = Field(ge=0)
    entry_count: int = Field(ge=0)
    leaves: list[AuditLeaf]
    merkle_root: str
    chain_status: Literal["pending", "on_chain"]
    recorded_at: str | None
    tx_hash: str | None
    explorer_url: str | None


class VoteResult(Model):
    post_id: str
    vote: Vote
    score: Score
    reasons: Reasons
    crowd: Crowd


class User(Model):
    uid: str
    email: str
    email_verified: bool
    display_name: str | None
    photo_url: str | None
    reputation: float = Field(ge=0, le=1)
    is_new_account: bool
    created_at: str | None
    privacy_notice_version: str | None


class ConsentRequest(Model):
    version: str = Field(min_length=1, max_length=32)


class VoteRecord(Model):
    post_id: str
    vote: Vote
    cast_at: str
    author_handle: str | None
    text: str
    trust_index: int = Score100
    band: Band


class VoteList(Model):
    votes: list[VoteRecord]


class NeedsVotesItem(Model):
    post_id: str
    author_handle: str | None
    text: str
    trust_index: int = Score100
    band: Band


class NeedsVotesList(Model):
    posts: list[NeedsVotesItem] = Field(max_length=50)


class RunSummary(Model):
    """What one scheduled run did; the fields after `merkle_root` are table 4.10's, each present
    only for the jobs it applies to."""

    job: Literal["recheck", "chain_batch", "chain_daily"]
    started_at: str
    finished_at: str
    processed: int = Field(ge=0)
    failed: int = Field(ge=0)
    tx_hashes: list[str] | None = None
    merkle_root: str | None = None
    pending: int | None = Field(default=None, ge=0)
    oldest_pending_seconds: int | None = Field(default=None, ge=0)
    due_left: int | None = Field(default=None, ge=0)
    balance_wei: str | None = Field(default=None, pattern=r"^[0-9]+$")
    balance_days_left: float | None = None


class ExplanationWord(Model):
    word: str = Field(min_length=1)
    direction: Literal["real", "fake"]
    weight: float = Field(ge=0, le=1)


class Explanation(Model):
    status: Literal["ready", "unavailable"]
    words: list[ExplanationWord] = Field(max_length=10)
    model_version: str
    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Health(Model):
    status: Literal["ok", "maintenance"]
    version: str
    model_loaded: bool
