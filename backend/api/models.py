"""Request and response bodies, one class per schema in docs/api/openapi.yaml (API v1.14)."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from pydantic.json_schema import SkipJsonSchema

Score100 = Field(ge=0, le=100)
Band = Literal["fake", "uncertain", "real"]
Vote = Literal["real", "fake"]
# How an account's own vote stands with a published fact-check (4.1.6.8); the rule is
# service/settlement.py's.
Settlement = Literal["waiting", "matched", "missed", "not_counted", "no_fact_check"]

# The contract's named strings: a post ID (service/post_id.py makes only these) and 32 bytes in
# hex, as the audit trail writes every hash and the post's random pseudonym (4.1.8.5). The post
# ID's pattern is also the one of the path parameter post_id (api/routes.py).
POST_ID_PATTERN = r"^(x:[0-9]+|text:[0-9a-f]{64})$"
PostId = Annotated[str, Field(pattern=POST_ID_PATTERN)]
Hex64 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def formatted(name: str):
    """A string the contract gives a format. The format is declared in the generated document
    and not checked by the model: the service writes these values in their format (backend/
    times.py, the links it is given), as the contract tests show; and a request's link is never
    refused for its form, since a link that is no X post is answered post_unreadable (B.13)."""
    return Annotated[str, Field(json_schema_extra={"format": name})]


DateTime = formatted("date-time")
Date = formatted("date")
Uri = formatted("uri")
Email = formatted("email")

# A field the service leaves out when it has nothing to say, and never sends as null, is
# declared `X | Absent = None`: the default lets it be left out, and SkipJsonSchema keeps null
# out of the generated schema, since the contract has the field optional and not null.
Absent = SkipJsonSchema[None]


def answer_schema(**statements):
    """The generated schema of an answer: without `additionalProperties`, which the contract
    writes on the request bodies only, since an answer may gain a field within a major version and
    a client ignores a field it does not know (4.1.3); with `statements`, what the contract says
    of the whole object. Only the schema changes: the model still refuses a field it does not
    have."""

    def update(schema: dict) -> None:
        schema.pop("additionalProperties", None)
        schema.update(statements)

    return update


def without_default(schema: dict) -> None:
    """Leaves a field's default out of its generated schema, where the contract writes none."""
    schema.pop("default", None)


class Model(BaseModel):
    """An answer's model; the request bodies are `RequestBody`. Every model refuses a field it
    does not have."""

    model_config = ConfigDict(extra="forbid", json_schema_extra=answer_schema())


class RequestBody(Model):
    """A request body. Its generated schema keeps `additionalProperties: false`, as the contract
    writes it: a request with a field the contract does not give is refused (400)."""

    model_config = ConfigDict(json_schema_extra=None)


class CheckRequest(RequestBody):
    # What the contract says of the whole request; `one_input` below enforces both.
    model_config = ConfigDict(
        json_schema_extra={
            "oneOf": [{"required": ["url"]}, {"required": ["text"]}],
            "dependentRequired": {"page_text": ["url"]},
        }
    )

    # A field left out is None, since the model never checks a default; a null sent is no string,
    # so it is refused like any request outside the contract (400). The generator writes no null
    # default, so the generated schema is the contract's.
    url: Uri = None
    text: Annotated[str, Field(min_length=1, max_length=5000)] = None
    page_text: Annotated[str, Field(min_length=1, max_length=5000)] = None
    override_gate: bool = False

    @model_validator(mode="after")
    def one_input(self) -> Self:
        if (self.url is None) == (self.text is None):
            raise ValueError("Send exactly one of url or text.")
        if self.page_text is not None and self.url is None:
            raise ValueError("page_text needs url.")
        return self


class VoteRequest(RequestBody):
    vote: Vote


class FeedbackRequest(RequestBody):
    helpful: StrictBool


class ReportRequest(RequestBody):
    option: Literal["different_claim", "broken_link", "other"]
    # A note left out is read as empty; the contract writes no default.
    note: str = Field(default="", max_length=500, json_schema_extra=without_default)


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
    post_id: PostId
    source: Literal["x", "text"]
    read_via: Literal["oembed", "page_text", "pasted"]
    url: Uri | None
    author_handle: str | None
    posted_at: DateTime | None
    first_checked_at: DateTime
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
    updated_at: DateTime
    model_version: str
    params_version: str


class ReasonItem(Model):
    factor: Literal["source", "website", "content", "crowd"]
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
    review_url: Uri | None
    review_date: Date | None
    next_recheck_at: DateTime | None
    recheck_until: Date | None
    searched: bool
    last_searched_at: DateTime | None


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
    voting_reopens_on: Date | None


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
    # Optional in the contract; the service sends it on every running check, a number or null.
    typical_seconds: float | None = None


class Check(Model):
    # What the contract says of the whole object: each status comes with its field. The service
    # sends a running check with its progress, a done one with its result, a failed one with its
    # error (service/check.py).
    model_config = ConfigDict(
        json_schema_extra=answer_schema(
            allOf=[
                {"if": {"properties": {"status": {"const": status}}}, "then": {"required": [field]}}
                for status, field in (
                    ("running", "progress"),
                    ("done", "result"),
                    ("failed", "error"),
                )
            ]
        )
    )

    check_id: str
    post_id: PostId
    status: Literal["running", "done", "failed"]
    from_cache: bool | Absent = None
    progress: Progress | Absent = None
    result: Result | Absent = None
    error: Error | Absent = None


class HistoryEntry(Model):
    v: int
    seq: int = Field(ge=1)
    at: DateTime
    day: Date
    before: int | None = Field(ge=0, le=100)
    after: int = Score100
    cause: Literal["first_check", "fact_check", "votes", "correction"]
    machine: int = Score100
    prev_hash: Hex64
    entry_hash: Hex64 | None
    chain_status: Literal["pending", "on_chain"]
    recorded_at: DateTime | None
    tx_hash: str | None
    explorer_url: Uri | None
    # 4.1.4.7: kept beside the canonical form, not in it; None only for an entry stored without one.
    params_version: str | None


class History(Model):
    post_id: PostId
    post_key: Hex64
    entries: list[HistoryEntry]


class AuditLeaf(Model):
    # None exactly when `erased`: a removed post's leaf keeps only its place (4.1.8, C.3).
    post_key: Hex64 | None
    seq: int = Field(ge=1)
    entry_hash: Hex64
    erased: bool


class AuditDay(Model):
    day: Date
    # Always 0: each day has a tree of its own (4.1.8.7, figure 4.13). The field stays, deprecated,
    # because the contract's v1 only adds fields (4.1.3.8).
    leaves_before: int = Field(ge=0, deprecated=True)
    entry_count: int = Field(ge=0)
    leaves: list[AuditLeaf]
    merkle_root: Hex64
    chain_status: Literal["pending", "on_chain"]
    recorded_at: DateTime | None
    tx_hash: str | None
    explorer_url: Uri | None


class VoteResult(Model):
    post_id: PostId
    vote: Vote
    score: Score
    reasons: Reasons
    crowd: Crowd


class PrivateRecord(Model):
    new_account: bool
    matched: int = Field(ge=0)
    missed: int = Field(ge=0)


class User(Model):
    uid: str
    email: Email
    email_verified: bool
    display_name: str | None
    photo_url: Uri | None
    reputation: float = Field(ge=0, le=1)
    is_new_account: bool
    record: PrivateRecord
    created_at: DateTime | None
    privacy_notice_version: str | None


class ConsentRequest(RequestBody):
    version: str = Field(min_length=1, max_length=32)


class VoteRecord(Model):
    post_id: PostId
    vote: Vote
    cast_at: DateTime
    author_handle: str | None
    text: str
    trust_index: int = Score100
    band: Band
    settlement: Settlement


class VoteList(Model):
    votes: list[VoteRecord]


class NeedsVotesItem(Model):
    post_id: PostId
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
    started_at: DateTime
    finished_at: DateTime
    processed: int = Field(ge=0)
    failed: int = Field(ge=0)
    tx_hashes: list[str] | Absent = None
    merkle_root: str | None = None
    # The bound sits on the number itself, so that the generated schema keeps it.
    pending: Annotated[int, Field(ge=0)] | Absent = None
    oldest_pending_seconds: Annotated[int, Field(ge=0)] | Absent = None
    due_left: Annotated[int, Field(ge=0)] | Absent = None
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
    text_sha256: Hex64


class Health(Model):
    status: Literal["ok", "maintenance"]
    version: str
    model_loaded: bool
