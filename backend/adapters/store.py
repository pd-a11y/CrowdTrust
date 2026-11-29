"""The store: the collections of system design 4.1.4, behind one interface with two implementations.

Documents have deterministic keys, so writes are idempotent and two business rules are properties
of the structure itself: one vote per account per post (`votes/{post_id}__{uid}`) and one record
per post (`posts/{post_id}`). Posts carry the vote totals, never the voters; votes and history
grow without bound, so they are collections of their own. `memory_store.MemoryStore` is for
development and tests; `firestore_store.FirestoreStore` is the hosted one. Both run a transaction
as a function, so that it can be retried on contention.

A store that cannot answer raises StoreUnavailable: table 4.9's one dependency that never
degrades, which the API turns into 503 with a Retry-After for the client.
"""

import dataclasses
import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

T = TypeVar("T")

REGISTRATION = "running__"


class StoreUnavailable(Exception):
    """The store did not answer (unavailable, exhausted, or a transaction aborted five times)."""


@dataclass
class PostRecord:
    """posts/{post_id}: what one check shows, the vote totals, and the derived query fields."""

    post: dict
    gate: dict
    # The contract's Machine object: M, C and S rounded half up (B.9), and the author's record as
    # the service built it for the score (B.10).
    machine: dict | None = None
    # M as the model returned it: the blend starts from it, so that M and the blended index are
    # each rounded once (B.9). None on a record written before it was kept; machine.m stands in.
    m_unrounded: float | None = None
    # The machine's reasons (source and content) in whole points that add up to machine.m minus
    # 50 (B.9); the crowd's item is added when the result is shown.
    items: list[dict] = field(default_factory=list)
    # The SHA-256 of the text the model scored, which is post.text (objective O3, 4.1.5): never in
    # the API; the word-level explanation (B.6) is matched to it.
    text_sha256: str | None = None
    fact_check: dict | None = None
    score: dict | None = None
    crowd: dict | None = None
    # Vote totals, so a vote reads and writes the post without reading the other votes (4.1.4).
    real_weight: float = 0.0
    fake_weight: float = 0.0
    real_votes: int = 0
    fake_votes: int = 0
    history_seq: int = 0
    # B.6, C.1: the word-level explanation {words, model_version, text_sha256, computed_at},
    # written once, the first time someone asks for it; not part of the result, the history or the
    # audit trail.
    word_explanation: dict | None = None
    # Derived fields for the two queries, kept by the same transaction that writes a score or a
    # vote.
    voting_open: bool = False
    needs_votes: bool = False
    recheck_active: bool = False
    recheck_due: str | None = None
    # The per-post key behind the chain's pseudonym (4.1.8); 32 random bytes, never returned by the
    # API.
    k_post: str = ""


@dataclass
class VoteRecord:
    """votes/{post_id}__{uid}; an anonymised vote gets a random key and no uid (FR-HS-5)."""

    post_id: str
    uid: str | None
    choice: str
    weight: float
    cast_at: str
    reputation_at_cast: float = 0.5
    anonymised: bool = False
    before_verdict: bool = True


@dataclass
class UserRecord:
    """users/{uid}; `right` and `wrong` are the Beta reputation's r and s (F7). The record is made
    when the account agrees to the privacy notice, and keeps the version it agreed to and when the
    server received the agreement (4.1.7, table 4.3)."""

    uid: str
    email: str
    display_name: str | None
    photo_url: str | None
    created_at: str
    right: int = 0
    wrong: int = 0
    privacy_notice_version: str | None = None
    consented_at: str | None = None


@dataclass
class AuthorRecord:
    """authors/{handle}: how fact-checks rated the author's posts (FR-MS-6, NFR-PR-4)."""

    handle: str
    right: int = 0
    wrong: int = 0
    true_count: int = 0
    false_count: int = 0
    removed: bool = False


@dataclass
class FeedbackRecord:
    """feedback/{post_id}__{participant_id}: one answer to "Was this explanation helpful?" per post
    and user-test participant, replaced when the participant answers again; no uid (table 4.3,
    C.1)."""

    post_id: str
    participant_id: str
    helpful: bool
    updated_at: str


@dataclass
class ReportRecord:
    """reports/{post_id}__{digest}: one report of a problem, the digest being the SHA-256 of its
    option and note; the same report again only raises `count`. `expires_at` (TTL) is 30 days after
    the first one and does not move; no uid and no IP (tables 4.3 and 4.4, C.1)."""

    post_id: str
    option: str
    note: str
    count: int
    created_at: str
    expires_at: str


def record_from[R](cls: type[R], data: dict) -> R:
    """A record from a stored document, which may come from an older or a newer version of the
    service: keys the record does not know are dropped, and fields the document lacks take their
    defaults (4.1.4: the database is not migrated, and reading code defaults missing fields)."""
    known = {f.name for f in dataclasses.fields(cls)}
    return cls(**{key: value for key, value in data.items() if key in known})


def new_post_key() -> str:
    return secrets.token_hex(32)


def vote_key(post_id: str, uid: str) -> str:
    return f"{post_id}__{uid}"


def history_key(post_id: str, seq: int) -> str:
    return f"{post_id}__{seq}"


def feedback_key(post_id: str, participant_id: str) -> str:
    return f"{post_id}__{participant_id}"


def report_key(post_id: str, option: str, note: str) -> str:
    """`post_id__digest`, the digest being the hex SHA-256 of the option and the note (C.1), one
    line apart: an option holds no line break, so two different reports never share a digest."""
    digest = hashlib.sha256(f"{option}\n{note}".encode()).hexdigest()
    return f"{post_id}__{digest}"


class Transaction(Protocol):
    """Reads and writes inside one transaction; Firestore wants all reads before the first write."""

    def get_post(self, post_id: str) -> PostRecord | None: ...
    def put_post(self, record: PostRecord) -> None: ...
    def get_vote(self, post_id: str, uid: str) -> VoteRecord | None: ...
    def put_vote(self, vote: VoteRecord) -> None: ...
    def get_user(self, uid: str) -> UserRecord | None: ...
    def put_user(self, user: UserRecord) -> None: ...
    def delete_user(self, uid: str) -> None: ...
    def get_author(self, handle: str) -> AuthorRecord | None: ...
    def put_author(self, author: AuthorRecord) -> None: ...
    def get_history_entry(self, post_id: str, seq: int) -> dict | None: ...
    def put_history_entry(self, entry: dict) -> None: ...
    def get_check(self, check_id: str) -> dict | None: ...
    def put_check(self, check: dict) -> None: ...
    def get_registration(self, key: str) -> dict | None: ...
    def put_registration(self, key: str, registration: dict) -> None: ...
    def delete_registration(self, key: str) -> None: ...
    def get_day_anchor(self, day: str) -> dict | None: ...
    def put_day_anchor(self, anchor: dict) -> None: ...
    def get_chain_batch(self, batch_id: str) -> dict | None: ...
    def put_chain_batch(self, batch: dict) -> None: ...
    def get_feedback(self, post_id: str, participant_id: str) -> FeedbackRecord | None: ...
    def put_feedback(self, feedback: FeedbackRecord) -> None: ...
    def get_report(self, post_id: str, option: str, note: str) -> ReportRecord | None: ...
    def put_report(self, report: ReportRecord) -> None: ...


class Store(Transaction, Protocol):
    """The same reads and writes outside a transaction, the runner, and the few queries."""

    def run(self, fn: Callable[[Transaction], T]) -> T: ...
    def history_of(self, post_id: str) -> list[dict]: ...
    def votes_of_post(self, post_id: str) -> list[VoteRecord]: ...
    def votes_of_user(self, uid: str) -> list[VoteRecord]: ...
    def anonymise_votes(self, uid: str) -> int: ...
    def posts_needing_votes(self, limit: int) -> list[PostRecord]: ...
    def posts_due_for_recheck(self, today: str, limit: int) -> list[PostRecord]: ...
    def pending_history(self, causes: tuple[str, ...]) -> list[dict]: ...
    def history_on_day(self, day: str, cause: str) -> list[dict]: ...
    def history_closed_on(self, day: str) -> list[dict]: ...
    def unfinished_chain_batches(self) -> list[dict]: ...
    def latest_anchor_before(self, day: str) -> dict | None: ...
    def first_history_day(self) -> str | None: ...
    def all_posts(self) -> list[PostRecord]: ...
