"""The store: the collections of system design 4.1.4, behind one interface with two implementations.

Documents have deterministic keys, so writes are idempotent and two business rules are properties
of the structure itself: one vote per account per post (`votes/{post_id}__{uid}`) and one record
per post (`posts/{post_id}`). Posts carry the vote totals, never the voters; votes and history
grow without bound, so they are collections of their own. `memory_store.MemoryStore` is for
development and tests; `firestore_store.FirestoreStore` is the hosted one. Both run a transaction
as a function (`Store.transaction(fn)`, figure 4.5), so that it can be retried on contention.

History is append-only (4.1.4): `append_history` creates an entry and fails with EntryExists if
its key is taken, so no entry is ever overwritten by a later one with the same number; `put_entry`
changes an existing entry, for the three changes the design allows (the day's votes accumulating
on the open entry, closing it, and its chain status). The one exception is a removed post
(UC-12): `erase_post` rewrites each of its entries as a tombstone, `ErasedEntry`, which keeps the
entry's leaf in its day's Merkle tree (4.1.8, C.3). The entry queries never return a tombstone;
only `history_closed_on`, the day's leaves, does.

A store that cannot answer raises StoreUnavailable: table 4.9's one dependency that never
degrades, which the API turns into 503 with a Retry-After for the client.
"""

import dataclasses
import hashlib
import math
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Protocol, TypeVar

from ..times import MALAYSIA, day_of, stamp

T = TypeVar("T")

REGISTRATION = "running__"


class StoreUnavailable(Exception):
    """The store did not answer (unavailable, exhausted, or a transaction aborted five times)."""


class EntryExists(Exception):
    """A history entry with this post and number exists already: history is append-only, so the
    transaction that tried to create it wrote nothing (4.1.4)."""


@dataclass
class PostRecord:
    """posts/{post_id}: what one check shows, the vote totals, and the derived query fields.

    The document is made when the post's first check registers (4.2.2, C.6). Until a check closes
    with a result it holds only the post's id in `post`, the pointer to the running check and the
    count of failed checks; `gate` is None, which is how the service tells such a document from a
    result."""

    post: dict
    gate: dict | None = None
    # The contract's Machine object: M, C and S rounded half up (B.9), and the author's record as
    # the service built it for the score (B.10).
    machine: dict | None = None
    # M as the model returned it: the blend starts from it, so that M and the blended index are
    # each rounded once (B.9). None on a record written before it was kept; machine.m stands in.
    m_unrounded: float | None = None
    # The machine's reasons (source, website when rated, and content) in whole points that add up
    # to machine.m minus 50 (B.9); the crowd's item is added when the result is shown.
    items: list[dict] = field(default_factory=list)
    # The SHA-256 of the text the model scored, which is post.text (objective O3, 4.1.5): never in
    # the API; the word-level explanation (B.6) is matched to it.
    text_sha256: str | None = None
    fact_check: dict | None = None
    score: dict | None = None
    crowd: dict | None = None
    # Vote totals, so a vote reads and writes the post without reading the other votes (4.1.4).
    # The weights are whole thousandths, added as integers, so the same votes give the same totals
    # in any order (4.1.5).
    real_weight: int = 0
    fake_weight: int = 0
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
    # Whether the post has votes: a recheck that cannot take every due post takes these first
    # (FR-FC-5, C.1, table 4.3).
    has_votes: bool = False
    # The post's pseudonym on the chain (4.1.8.5, table 4.3): 32 random bytes as 64 lowercase hex
    # digits, made by `new_post_key` when the document is first created (Checks._register) and
    # never changed while the document lives. Every history entry of the post takes it from here,
    # and GET /posts/{post_id}/history returns it. There is no default made on reading: a
    # document stored without it reads "", and the recorder refuses to close an entry under that.
    post_key: str = ""
    # 4.2.2, C.6: checks/{running_check_id} is the check registered on the post; None when none
    # runs. The closing transaction writes only while it still names its own check.
    running_check_id: str | None = None
    # Table 4.9, B.2: the checks in a row in which the model failed on the post, under the model
    # version `failed_model_version`; at 3 the post answers check_failed until that version changes.
    check_failures: int = 0
    failed_model_version: str | None = None
    # Table 4.3, 4.2.2: the claim_hash of the verdict whose settlement this post has written, in
    # the transaction that wrote the verdict; a second pass over the same verdict finds it and
    # settles nothing (I7). None until a verdict is settled.
    settled_fact_check: str | None = None
    # 4.2.5: the claim_hash of each fact-check an administrator corrected on this post, a match to
    # the wrong post; a later search that finds one of them stores nothing found. Never returned by
    # the API.
    excluded_claims: list[str] = field(default_factory=list)
    # 4.2.5, I5: the Malaysian day (YYYY-MM-DD) from which the post takes votes again after a
    # correction, whose transaction closed that day's votes entry. None when no correction ran;
    # once the day has come it is kept and means nothing more. Never returned by the API.
    voting_reopens_on: str | None = None


@dataclass
class CheckRecord:
    """checks/{check_id}: one check registered on a post (4.2.2, figure 4.3, C.6).

    `status` is running, done or failed; `started_at` is when it registered, from which a poller
    works out its stage and whether its lease has ended (4.1.3: nothing between the registration
    and the close is written, and an expired lease is derived, never written). `expires_at` is
    the TTL that removes the document (table 4.4). `error` is the Error body of a failed check. The
    result of a done check is the post's."""

    check_id: str
    post_id: str
    status: str
    started_at: str
    expires_at: str
    error: dict | None = None


@dataclass
class VoteRecord:
    """votes/{post_id}__{uid}; an anonymised vote gets a random key and no uid (FR-HS-5).

    `weight` and `reputation_at_cast` are whole thousandths (4.1.5): 200 is a weight of 0.2.

    `settled` is the vote's result once a verdict is settled (table 4.3, C.6): `right` when the
    vote matched the verdict, `wrong` when it did not. None when it was not counted (cast on or
    after the fact-check's publication day, a verdict with no review date, a mixed rating) or no
    verdict is settled yet. A correction reverses a settlement by it (4.2.2)."""

    post_id: str
    uid: str | None
    choice: str
    weight: int
    cast_at: str
    reputation_at_cast: int = 500
    anonymised: bool = False
    before_verdict: bool = True
    settled: str | None = None


@dataclass
class UserRecord:
    """users/{uid}; `r` and `s` are the Beta reputation's two counts (F7, table 4.3, C.1): the
    account's votes a settled fact-check agreed and disagreed with. The record is made when the
    account agrees to the privacy notice, and keeps the version it agreed to and when the server
    received the agreement (4.1.7, table 4.3).

    `email_verified` is the ID token's claim as the service last saw it (table 4.3): written when
    the account agrees to the notice, and brought up to date by the account's vote when the token
    says otherwise. The token stays the authority: nothing reads this field to decide anything,
    and GET /me answers the token's value. A record stored without it reads as False, not known to
    be verified. It is keyword-only so it can stand where table 4.3 lists it, after the email."""

    uid: str
    email: str
    email_verified: bool = field(default=False, kw_only=True)
    display_name: str | None
    photo_url: str | None
    created_at: str
    r: int = 0
    s: int = 0
    privacy_notice_version: str | None = None
    consented_at: str | None = None
    # When the account was disabled by voiding a group of accounts (4.1.7, table 4.3, C.2): the
    # vote refuses it. Only voiding writes it (service/voiding.py).
    disabled_at: str | None = None


@dataclass
class Tombstone:
    """users/{uid} once the account is deleted (4.1.7, C.2): it takes the place of the account's
    record, so a token of the deleted account that has not expired yet finds it and is refused,
    and no call makes the record again (FR-VT-6). The document holds only `deleted_at` and
    `expires_at`, 24 hours later, on which the TTL of `users` removes it; an account's record has
    no `expires_at`, so the TTL never touches one. The email, the name, the picture and the
    reputation went with the record it replaced. `uid` is the document's key, not a field."""

    uid: str
    deleted_at: str
    expires_at: str

    def document(self) -> dict:
        return {"deleted_at": self.deleted_at, "expires_at": self.expires_at}


def user_from(uid: str, data: dict | None) -> "UserRecord | Tombstone | None":
    """users/{uid} as stored: none, a tombstone (a document with `deleted_at`), or a record."""
    if data is None:
        return None
    if "deleted_at" in data:
        return Tombstone(uid, data["deleted_at"], data["expires_at"])
    return record_from(UserRecord, data)


@dataclass
class AuthorRecord:
    """authors/{handle}: how fact-checks rated the author's posts (FR-MS-6, NFR-PR-4); `r` and `s`
    are the Beta counts (table 4.3)."""

    handle: str
    r: int = 0
    s: int = 0
    true_count: int = 0
    false_count: int = 0
    removed: bool = False


@dataclass
class HistoryEntry:
    """history/{post_id}__{seq}: one change of a post's score (table 4.3, 4.1.8).

    `machine`, `real_votes` and `fake_votes` are the audit fields of table 4.7 beside `before` and
    `after`; `v`, `post_key` and `prev_hash` complete the canonical form whose hash is
    `entry_hash`. `post_key` is the post's pseudonym, read from the post document when the entry
    is written (4.1.8.5, C.8), so every entry of a post carries the same one. Once closed, it is a
    leaf of the Merkle tree of its `day` (4.1.8.7, C.7). `chain_status` is `open` while the day's
    votes still accumulate on it, `pending` once it is closed and waits for the chain, `on_chain`
    once the transaction that carries it has two confirmations (C.1, C.3); `batch_id`, `tx_hash`
    and `recorded_at` are written then, once. `closed_at` is when the entry was closed and began
    to wait for the chain: the age of the oldest pending entry counts from it (table 4.10). It is
    kept in the store only, and is no part of the canonical form or the hash.

    `params_version` is the version of the scoring parameters behind the score after the change
    (4.1.4.7): the version in force when the entry was written, and for the day's votes entry the
    version at the day's last vote, the one its `after` was blended with. It is no part of the
    canonical form either: `v` stays 1 and the hash does not cover it. None on an entry stored
    before it was kept."""

    post_id: str
    seq: int
    at: str
    day: str
    before: int | None
    after: int
    cause: str
    machine: int | None = None
    real_votes: int = 0
    fake_votes: int = 0
    v: int = 1
    post_key: str | None = None
    prev_hash: str | None = None
    entry_hash: str | None = None
    chain_status: str = "pending"
    batch_id: str | None = None
    tx_hash: str | None = None
    recorded_at: str | None = None
    closed_at: str | None = None
    params_version: str | None = None


@dataclass
class ErasedEntry:
    """A history entry of a removed post, rewritten as a tombstone (C.3, table 4.4, UC-12).

    It keeps only what its day's Merkle tree needs: the day and the pseudonym and number that
    place the leaf among the day's leaves, the entry's hash, which is the leaf, and the mark
    (4.1.8.5: a lawful erasure leaves a tombstone, so every day's root can still be rebuilt). The
    pseudonym is kept in the database only to order the day's leaves: GET /audit/{day} gives an
    erased leaf with post_key null (C.3). It is stored under a random key (`erased_key`), with no
    post id in the key or the document, so nothing leads from the post to it. These five fields
    are the whole document."""

    day: str
    post_key: str
    seq: int
    entry_hash: str
    erased: bool = True

    def document(self) -> dict:
        return dataclasses.asdict(self)


def erased_key() -> str:
    """The key of a tombstone in `history`: 32 random hex characters (C.3)."""
    return secrets.token_hex(16)


def history_from(data: dict) -> "HistoryEntry | ErasedEntry":
    """A document of `history` as stored: a tombstone (it has `erased`) or an entry."""
    if data.get("erased"):
        return record_from(ErasedEntry, data)
    return record_from(HistoryEntry, data)


def tombstone_of(entry: HistoryEntry, close: Callable[[HistoryEntry], HistoryEntry]) -> ErasedEntry:
    """The tombstone of one entry of a post being erased. An entry still open (the day's votes)
    has no hash yet, so it is closed first with `close`, the chain recorder's: its leaf is then
    one of its day's leaves like any other (4.1.8). The store itself computes no hash."""
    if entry.entry_hash is None:
        entry = close(entry)
    return ErasedEntry(entry.day, entry.post_key, entry.seq, entry.entry_hash)


# Firestore's limit on the writes of one transaction, as its documentation has given it (the
# installed client sets none of its own). Erasing a post writes each entry's tombstone, deletes the
# entry, deletes each vote and deletes the post: 2E + V + 1 writes.
TRANSACTION_WRITES = 500


def erasure_writes(entries: int, votes: int) -> int:
    """The writes of erasing a post with `entries` history entries and `votes` votes."""
    return 2 * entries + votes + 1


class TooManyWrites(Exception):
    """Erasing this post would take more writes than one transaction holds; nothing was written,
    and the administrator's script reports the post instead of erasing it."""

    def __init__(self, post_id: str, writes: int):
        super().__init__(f"{post_id}: {writes} writes, more than {TRANSACTION_WRITES}")
        self.post_id = post_id
        self.writes = writes


def check_writes(post_id: str, entries: int, votes: int) -> None:
    """Raises TooManyWrites when the erasure would not fit in one transaction."""
    writes = erasure_writes(entries, votes)
    if writes > TRANSACTION_WRITES:
        raise TooManyWrites(post_id, writes)


def author_tombstone(handle: str) -> dict:
    """authors/{handle} once the author's record is removed (table 4.4, UC-12): only the handle
    and the mark, a list of whom not to record again; the counts went with the record."""
    return {"handle": handle, "removed": True}


@dataclass
class DayAnchor:
    """day_anchors/{day}: the root of one Malaysian day's Merkle tree and the number of its leaves
    (table 4.3; one tree a day, 4.2.4 and figure 4.13). The leaves are the day's own: the closed
    entries and tombstones whose `day` is that day, in (post_key, seq) order
    (`Store.history_closed_on`, C.7). `entry_count` is how many there are and `merkle_root` the
    RFC 6962 root of their tree, the entryCount and merkleRoot of the day's DayRecorded; a day
    without entries has 0 and the empty tree's root, SHA-256 of the empty string (4.1.8.7). No
    day's anchor depends on another day's.

    `tx_hash` is the transaction that records the root (FR-HS-7): None until it is signed, saved
    before it is broadcast, replaced by a fee bump's hash, None again if it reverted. `recorded_at`
    is the block's time once two confirmations hold, which makes the day `on_chain`.

    `balance_wei` is the recorder's wallet balance the daily run read when it saved the anchor, in
    wei as a string of digits, None when the read failed: a chain run compares it with its own to
    know the last seven days' spending (table 4.10). It is no part of the root or of any hash."""

    day: str
    entry_count: int
    merkle_root: str
    tx_hash: str | None = None
    recorded_at: str | None = None
    balance_wei: str | None = None


@dataclass
class InFlight:
    """The one transaction a chain job has in flight, kept in the job's registration (table 4.3,
    C.3): what was signed, its nonce, its hash and the hashes it replaced, and what it carries.

    `kind` is `entries` (a recordBatch of `records`, one per entry of `entries`, the `{post_id,
    seq}` of each in order) or `day` (the recordDay of the anchor of `day`). `replaced` holds the
    earlier hashes, oldest first; `raw` the signed bytes, broadcast again as they are; `status` is
    `signed` until a broadcast was taken, then `sent`. A rerun sends the same bytes, or signs a
    replacement from `records` with the same nonce (4.2.2)."""

    batch_id: str
    kind: str
    nonce: int
    tx_hash: str
    replaced: list[str] = field(default_factory=list)
    raw: str = ""
    bump: int = 0
    status: str = "signed"
    signed_at: str = ""
    sent_at: str | None = None
    entries: list[dict] = field(default_factory=list)
    records: list[dict] = field(default_factory=list)
    day: str | None = None


@dataclass
class JobRegistration:
    """checks/running__job:<job>: a scheduled job's registration (table 4.3, C.7). It
    holds the lease of the run under way, `run_id` until `lease_until`, and, for the chain jobs,
    the transaction in flight as an `InFlight` dictionary. It has no `expires_at`, so the TTL of
    `checks` never removes it: a transaction in flight must outlive the run that sent it."""

    job: str
    run_id: str | None = None
    lease_until: str | None = None
    in_flight: dict | None = None

    def flight(self) -> InFlight | None:
        """The transaction in flight as a record, or None when the slot is empty."""
        return record_from(InFlight, self.in_flight) if self.in_flight else None


class LeaseLost(Exception):
    """The run no longer holds its job's lease: another run took it over, or it ended (C.7)."""


def holds(tx: "Transaction", job: str, run_id: str, now: str) -> JobRegistration:
    """Reads the job's registration in the caller's transaction and returns it while `run_id`
    still holds the lease at `now` (a stamp); otherwise raises LeaseLost, and the run stops
    (C.7: a job checks before each step that the registration is still its own)."""
    registration = tx.get_job(job)
    if registration is None or registration.run_id != run_id:
        raise LeaseLost(job)
    if registration.lease_until is None or registration.lease_until <= now:
        raise LeaseLost(job)
    return registration


def job_key(job: str) -> str:
    """The document key of a job's registration in `checks`."""
    return f"{REGISTRATION}job:{job}"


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


@dataclass
class CacheEntry:
    """factcheck_cache/{claim_hash}: what a fact-check search found for one claim, kept as the
    API's terms allow (figure 4.3, FR-FC-4). The fact-check module decides what it keeps and for
    how long; `expires_at` is the TTL field that removes it."""

    claim_hash: str
    query_text: str
    results: list[dict]
    fetched_at: str
    expires_at: str


@dataclass
class RateLimitEntry:
    """rate_limits/{kind}__{ip or uid}: the counts of one key in its current clock minute and its
    current Malaysian day, in one document (table 4.3, 4.1.7). `expires_at` is the end of that
    day; the TTL removes the document within 24 hours after it, long before NFR-PR-2's 30 days."""

    key: str
    minute_start: str
    minute_count: int
    day_start: str
    day_count: int
    expires_at: str


@dataclass(frozen=True)
class Refused:
    """What `Store.hit` answers when a limit is reached: the window (`minute` or `day`), the whole
    seconds until it ends, which is the request's retry_after, and the moment it ends."""

    window: str
    retry_after: int
    until: datetime


def count_hit(
    entry: RateLimitEntry | None,
    key: str,
    per_minute: int,
    per_day: int | None,
    now: datetime,
) -> tuple[RateLimitEntry | None, Refused | None]:
    """One request against fixed windows, the clock minute and the Malaysian day (4.1.7): a window
    whose start is not the current one starts again; a count that has reached its limit refuses,
    the day first, since its wait is the longer; otherwise both counts go up by one. Returns the
    entry to write, or the refusal, which writes nothing. `per_day` None is no daily limit."""
    minute = now.astimezone(UTC).replace(second=0, microsecond=0)
    day = day_of(now)
    day_end = datetime.combine(
        datetime.fromisoformat(day).date() + timedelta(days=1), time(), MALAYSIA
    )
    minute_count = entry.minute_count if entry and entry.minute_start == stamp(minute) else 0
    day_count = entry.day_count if entry and entry.day_start == day else 0
    if per_day is not None and day_count >= per_day:
        return None, Refused("day", _seconds_until(day_end, now), day_end)
    if minute_count >= per_minute:
        minute_end = minute + timedelta(minutes=1)
        return None, Refused("minute", _seconds_until(minute_end, now), minute_end)
    counted = RateLimitEntry(
        key, stamp(minute), minute_count + 1, day, day_count + 1, stamp(day_end)
    )
    return counted, None


def due_by(page: list[PostRecord], day: str) -> list[PostRecord]:
    """The posts of a page ordered by `recheck_due` that are due on `day`: the first one due later
    ends the page, so the query needs no range (4.1.4)."""
    due = []
    for record in page:
        if (record.recheck_due or "") > day:
            break
        due.append(record)
    return due


def _seconds_until(end: datetime, now: datetime) -> int:
    return max(1, math.ceil((end - now).total_seconds()))


# The objects kept inside a post's document (figure 4.3), each with every field this version
# writes. They are read as the record itself is (4.1.4): a key that is not listed is dropped, and a
# listed field the document lacks takes the default given for it. ALWAYS marks a field written
# since the first version: it has no default, and a document without it is left as it is, so the
# fault shows. A field added later is listed with the value that stands for "not recorded", which
# the contract allows, since an added field is nullable or may be left out (4.1.3).
ALWAYS = object()


def _always(*names: str) -> dict[str, object]:
    return dict.fromkeys(names, ALWAYS)


POST_PARTS: dict[str, dict[str, object]] = {
    "post": _always(
        "post_id",
        "source",
        "read_via",
        "url",
        "author_handle",
        "posted_at",
        "first_checked_at",
        "text",
    ),
    "gate": _always("status", "reason", "overridden"),
    "machine": _always("m", "c", "s", "author", "website_rating"),
    "fact_check": {
        **_always(
            "found",
            "applies",
            "stance",
            "claim_text",
            "rating_text",
            "mapped_score",
            "publisher",
            "review_url",
            "review_date",
            "next_recheck_at",
            "recheck_until",
            "searched",
            "last_searched_at",
        ),
        # The fact-check module's hash of the claim reviewed (figure 4.3), added after the first
        # release; the post's settled_fact_check names a settled verdict by it.
        "claim_hash": None,
    },
    "score": _always(
        "trust_index",
        "band",
        "basis",
        "blended_index",
        "blended_band",
        "updated_at",
        "model_version",
        "params_version",
    ),
    "crowd": _always(
        "weight_level",
        "low_weight_reason",
        "weight",
        "real_share",
        "n_eff",
        "real_votes",
        "fake_votes",
        "effect",
        "label",
    ),
}
# The fields of those objects that the store keeps and the API never returns: the contract's
# FactCheck has no claim_hash.
STORE_ONLY: dict[str, set[str]] = {"fact_check": {"claim_hash"}}
# The author's record inside `machine`, and one of the reasons in `items`.
AUTHOR_FIELDS = _always("handle", "reputation", "true_count", "false_count")
REASON_FIELDS = _always("factor", "effect", "label")


def part_from(fields: dict[str, object], data: dict | None) -> dict | None:
    """One object of a post's document with the listed fields only: the ones the document has, and
    the default of each one it lacks that has a default."""
    if data is None:
        return None
    part = {}
    for name, default in fields.items():
        if name in data:
            part[name] = data[name]
        elif default is not ALWAYS:
            part[name] = default
    return part


def record_from[R](cls: type[R], data: dict) -> R:
    """A record from a stored document, which may come from an older or a newer version of the
    service: keys the record does not know are dropped, and fields the document lacks take their
    defaults (4.1.4: the database is not migrated, and reading code defaults missing fields). The
    objects inside a post are read the same way, by POST_PARTS."""
    known = {f.name for f in dataclasses.fields(cls)}
    record = cls(**{key: value for key, value in data.items() if key in known})
    if isinstance(record, PostRecord):
        for name, fields in POST_PARTS.items():
            setattr(record, name, part_from(fields, getattr(record, name)))
        if record.machine and record.machine.get("author"):
            record.machine["author"] = part_from(AUTHOR_FIELDS, record.machine["author"])
        record.items = [part_from(REASON_FIELDS, item) for item in record.items]
    return record


def new_post_key() -> str:
    """A post's pseudonym (4.1.8.5): 32 random bytes as 64 lowercase hex digits. Made once, when
    the post document is first created, so it is not derived from the post ID and a post checked
    again after its erasure gets a new one (C.2)."""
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
    def delete_vote(self, post_id: str, uid: str) -> None: ...
    def votes_of_post(self, post_id: str) -> list[VoteRecord]:
        """A post's votes, earliest first (index post_id + cast_at); in a transaction, a query
        whose documents join the transaction's reads."""
        ...

    def get_user(self, uid: str) -> UserRecord | Tombstone | None: ...
    def put_user(self, user: UserRecord) -> None: ...
    def put_tombstone(self, tombstone: Tombstone) -> None: ...
    def get_author(self, handle: str) -> AuthorRecord | None: ...
    def put_author(self, author: AuthorRecord) -> None: ...
    def put_author_tombstone(self, handle: str) -> None:
        """authors/{handle} becomes exactly {handle, removed: true} (table 4.4, UC-12); get_author
        then reads a removed author with zero counts."""
        ...

    def append_history(self, entry: HistoryEntry) -> None: ...
    def get_entry(self, post_id: str, seq: int) -> HistoryEntry | None: ...
    def put_entry(self, entry: HistoryEntry) -> None: ...
    def get_check(self, check_id: str) -> CheckRecord | None: ...
    def put_check(self, check: CheckRecord) -> None: ...
    def get_job(self, job: str) -> JobRegistration | None: ...
    def put_job(self, registration: JobRegistration) -> None: ...
    def get_anchor(self, day: str) -> DayAnchor | None: ...
    def put_anchor(self, anchor: DayAnchor) -> None: ...
    def get_feedback(self, post_id: str, participant_id: str) -> FeedbackRecord | None: ...
    def put_feedback(self, feedback: FeedbackRecord) -> None: ...
    def get_report(self, post_id: str, option: str, note: str) -> ReportRecord | None: ...
    def put_report(self, report: ReportRecord) -> None: ...
    def get_cache(self, claim_hash: str) -> CacheEntry | None: ...
    def put_cache(self, entry: CacheEntry) -> None: ...


class Store(Transaction, Protocol):
    """The same reads and writes outside a transaction, the runner, and the few queries."""

    def transaction(self, fn: Callable[[Transaction], T]) -> T: ...
    def entries_of(self, post_id: str) -> list[HistoryEntry]: ...
    def votes_of(self, uid: str) -> list[VoteRecord]: ...
    def posts_needing_votes(self, limit: int) -> list[PostRecord]: ...
    def posts_due_for_recheck(self, day: str, limit: int) -> list[PostRecord]: ...
    def pending_entries(self, limit: int) -> list[HistoryEntry]: ...
    def count_pending(self) -> int: ...
    def history_on_day(self, day: str, cause: str) -> list[HistoryEntry]: ...
    def history_closed_on(self, day: str) -> list[HistoryEntry | ErasedEntry]:
        """The leaves of a day's Merkle tree: the closed entries whose `day` is that day and the
        tombstones of erased ones, in (post_key, seq) order (C.7). The date of the entry decides,
        not the moment of closing, so a root computed late equals one computed on time, and a
        day's leaves are the same before and after an erasure (4.1.8, C.3)."""
        ...

    def unrecorded_anchors(self) -> list[DayAnchor]:
        """The anchors whose root has no transaction yet, oldest day first: the roots the chain
        jobs still have to send."""
        ...

    def latest_anchor_before(self, day: str) -> DayAnchor | None:
        """The anchor of the latest day before `day`, or None. The daily job anchors the days
        after it, and a chain run counts the week's spending back from its day (table 4.10)."""
        ...

    def first_history_day(self) -> str | None:
        """The earliest `day` in `history`, tombstones included, or None: the first day the daily
        job anchors when there is no anchor yet."""
        ...

    def all_reports(self) -> list[ReportRecord]:
        """Every stored report of a problem, in no particular order (UC-14): the person on call
        reads them all, and a report is kept 30 days (table 4.4), so the collection stays small.
        A query on the whole collection, so no index."""
        ...

    def posts_of_author(self, handle: str) -> list[str]:
        """The ids of the posts whose `post.author_handle` is `handle` (UC-12): equality on one
        field, so no composite index."""
        ...

    def erase_post(self, post_id: str, close: Callable[[HistoryEntry], HistoryEntry]) -> int | None:
        """Erases a post in one transaction (table 4.4, C.3, UC-12): reads the post, its history
        entries and its votes (anonymised ones included) before the first write; writes each
        entry again as an ErasedEntry under a random key (an open one closed first by `close`) and
        deletes the original; deletes the votes; deletes the post. The tombstones keep the
        pseudonym only to order their days' leaves, under random keys and without the post id, so
        the post's document and entries were the last link in the database between the post and
        its pseudonym; a backup keeps that link until it is deleted or expires (4.1.8.5, C.3).
        Returns the number of entries erased; None, writing nothing, when there is no post.
        Raises TooManyWrites, writing nothing, when it would not fit in one transaction."""
        ...

    def hit(
        self, key: str, per_minute: int, per_day: int | None, now: datetime
    ) -> Refused | None: ...
    def delete_expired_rate_limits(self, before: datetime, limit: int) -> int:
        """Deletes the rate-limit records whose `expires_at` is earlier than `before`, the
        oldest first, at most `limit`, and returns how many (UC-15: the recheck's review of
        what the TTL missed). A record that was counted again since it was found is in use
        and stays. The keys hold an address or an account: none leaves the store."""
        ...
