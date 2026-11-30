"""The hosted store: the collections of system design 4.1.4 in Firestore, behind the same
interface as MemoryStore.

Figure 4.5's `transaction(fn)` runs `fn` as a function, and runs it again when Firestore aborts its
commit because another transaction changed what it read (ABORTED): five attempts at most, with a
short pause between them; every read in it comes before the first write. Anything Firestore cannot
do in time becomes StoreUnavailable, which the API turns into 503 with Retry-After 1 (table 4.9).
The security rules deny every client read and write (NFR-SC-3); only the service, through the
Admin credentials, reaches the database.

Collections (prefixed in tests, so each test has its own): posts, votes, users, authors, history,
checks (with a TTL on `expires_at`; it also holds the jobs' registrations, `running__job:<job>`,
which have no `expires_at`, so the TTL never removes one), day_anchors, feedback, and, with a TTL
on `expires_at`, reports, factcheck_cache, rate_limits and users (where only a deleted account's
tombstone has the field). A history entry is created with `create`, which fails if its key exists
(append-only, 4.1.4). A document is read through `record_from`, so one written by
an older or a newer version of the service still reads (4.1.4).
"""

import random
import secrets
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TypeVar

from .store import (
    REGISTRATION,
    AuthorRecord,
    CacheEntry,
    CheckRecord,
    DayAnchor,
    EntryExists,
    FeedbackRecord,
    HistoryEntry,
    JobRegistration,
    PostRecord,
    RateLimitEntry,
    ReportRecord,
    StoreUnavailable,
    VoteRecord,
    author_tombstone,
    check_writes,
    count_hit,
    due_by,
    erased_key,
    feedback_key,
    history_from,
    history_key,
    job_key,
    record_from,
    report_key,
    tombstone_of,
    user_from,
    vote_key,
)

T = TypeVar("T")

MAX_ATTEMPTS = 5
# The pause before the second, third, ... attempt, with jitter. The client library would retry at
# once and rely on the server to give a retried transaction its place in line; the emulator does
# not, and fifty contenders then abort one another in lockstep until every attempt is spent.
BACKOFF_S = (0.2, 0.4, 0.8, 1.6)


def _pause(attempt: int) -> float:
    base = BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)]
    return random.uniform(0.5 * base, 1.5 * base)


# Fields that hold a time for a TTL policy: written as Timestamps, read back as ISO strings.
TIMESTAMPS = ("expires_at",)


def _aborted(error: BaseException | None) -> bool:
    from google.api_core import exceptions as gexc

    while error is not None:
        if isinstance(error, gexc.Aborted):
            return True
        error = error.__cause__
    return False


def _to_doc(data: dict) -> dict:
    out = {}
    for k, v in data.items():
        if k in TIMESTAMPS and isinstance(v, str):
            out[k] = datetime.fromisoformat(v.replace("Z", "+00:00"))
        else:
            out[k] = v
    return out


def _from_doc(data: dict) -> dict:
    out = {}
    for k, v in data.items():
        if k in TIMESTAMPS and isinstance(v, datetime):
            out[k] = v.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")  # service.stamp()
        else:
            out[k] = v
    return out


class _Access:
    """The reads and writes of one transaction, or direct ones when `transaction` is None."""

    def __init__(self, store: "FirestoreStore", transaction):
        self._store = store
        self._tx = transaction

    # A write in a transaction is only kept by the transaction until its commit, which is one
    # call with no time limit of ours (see FirestoreStore); a read or a direct write is a call of
    # its own, bounded by the store's limit.

    def _get(self, collection: str, key: str) -> dict | None:
        ref = self._store._col(collection).document(key)
        bound = self._store._bound()
        if self._tx is not None:
            snapshot = ref.get(transaction=self._tx, **bound)
        else:
            snapshot = ref.get(**bound)
        return _from_doc(snapshot.to_dict()) if snapshot.exists else None

    def _set(self, collection: str, key: str, data: dict) -> None:
        ref = self._store._col(collection).document(key)
        if self._tx is not None:
            self._tx.set(ref, _to_doc(data))
        else:
            ref.set(_to_doc(data), **self._store._bound())

    def _delete(self, collection: str, key: str) -> None:
        ref = self._store._col(collection).document(key)
        if self._tx is not None:
            self._tx.delete(ref)
        else:
            ref.delete(**self._store._bound())

    def replace_documents(self, items: list[tuple]) -> list[int]:
        """In a transaction, for the point repair (4.2.5): each item is (ref, expected, data), and
        every raw document `data` takes the place of the one at its `ref`, but only if every one
        of those documents still is its `expected` (a document that is gone reads as None, so it
        is not). The positions of the items whose document is not: when there is none all were
        written, and otherwise none was."""
        moved = []
        for position, (ref, expected, _) in enumerate(items):
            snapshot = ref.get(transaction=self._tx, **self._store._bound())
            if snapshot.to_dict() != expected:
                moved.append(position)
        if not moved:
            for ref, _, data in items:
                self._tx.set(ref, data)
        return moved

    def get_post(self, post_id):
        data = self._get("posts", post_id)
        return record_from(PostRecord, data) if data else None

    def put_post(self, record):
        self._set("posts", record.post["post_id"], asdict(record))

    def get_vote(self, post_id, uid):
        data = self._get("votes", vote_key(post_id, uid))
        return record_from(VoteRecord, data) if data else None

    def put_vote(self, vote):
        if vote.uid:
            key = vote_key(vote.post_id, vote.uid)
        else:
            key = f"{vote.post_id}__deleted_{secrets.token_hex(8)}"
        self._set("votes", key, asdict(vote))

    def delete_vote(self, post_id, uid):
        self._delete("votes", vote_key(post_id, uid))

    def _documents(self, query) -> list:
        """A query's documents, bounded by the store's limit. In a transaction the query runs in
        it (`stream(transaction=...)`), so its documents join the transaction's reads and a write
        to one of them before the commit makes the commit fail and run again."""
        bound = self._store._bound()
        if self._tx is not None:
            return list(query.stream(transaction=self._tx, **bound))
        return list(query.stream(**bound))

    def _of_post(self, collection: str, post_id: str):
        """The query on a collection's `post_id`, equality on one field."""
        from google.cloud.firestore_v1.base_query import FieldFilter

        return self._store._col(collection).where(filter=FieldFilter("post_id", "==", post_id))

    def votes_of_post(self, post_id):
        """A post's votes, earliest first (index post_id + cast_at), in the transaction when there
        is one (`_documents`)."""
        documents = self._documents(self._of_post("votes", post_id).order_by("cast_at"))
        return [record_from(VoteRecord, _from_doc(d.to_dict())) for d in documents]

    def erase(self, post_id, close):
        """The reads and writes of FirestoreStore.erase_post, in this transaction: the post, its
        entries and its votes are read first (the two queries in the transaction); then the
        tombstones, under random keys, and the deletions, the votes by their references, so the
        random key of an anonymised vote never leaves the store."""
        if self._get("posts", post_id) is None:
            return None
        entries = self._documents(self._of_post("history", post_id))
        votes = self._documents(self._of_post("votes", post_id))
        check_writes(post_id, len(entries), len(votes))
        tombstones = [
            tombstone_of(record_from(HistoryEntry, _from_doc(d.to_dict())), close) for d in entries
        ]
        for tombstone in tombstones:
            self._set("history", erased_key(), tombstone.document())
        for document in entries + votes:
            self._tx.delete(document.reference)
        self._delete("posts", post_id)
        return len(entries)

    def get_user(self, uid):
        return user_from(uid, self._get("users", uid))

    def put_user(self, user):
        self._set("users", user.uid, asdict(user))

    def put_tombstone(self, tombstone):
        self._set("users", tombstone.uid, tombstone.document())

    def get_author(self, handle):
        data = self._get("authors", handle)
        return record_from(AuthorRecord, data) if data else None

    def put_author(self, author):
        self._set("authors", author.handle, asdict(author))

    def put_author_tombstone(self, handle):
        self._set("authors", handle, author_tombstone(handle))

    def append_history(self, entry):
        """A create: Firestore refuses it, and with it the whole transaction, if the key exists."""
        ref = self._store._col("history").document(history_key(entry.post_id, entry.seq))
        if self._tx is not None:
            self._tx.create(ref, _to_doc(asdict(entry)))
        else:
            ref.create(_to_doc(asdict(entry)), **self._store._bound())

    def get_entry(self, post_id, seq):
        data = self._get("history", history_key(post_id, seq))
        return record_from(HistoryEntry, data) if data else None

    def put_entry(self, entry):
        self._set("history", history_key(entry.post_id, entry.seq), asdict(entry))

    def get_check(self, check_id):
        # C.6: the scheduled jobs' leases are kept in the same collection, under REGISTRATION;
        # such a key is no check's id.
        if check_id.startswith(REGISTRATION):
            return None
        data = self._get("checks", check_id)
        return record_from(CheckRecord, data) if data else None

    def put_check(self, check):
        self._set("checks", check.check_id, asdict(check))

    def get_job(self, job):
        data = self._get("checks", job_key(job))
        return record_from(JobRegistration, data) if data else None

    def put_job(self, registration):
        self._set("checks", job_key(registration.job), asdict(registration))

    def get_anchor(self, day):
        data = self._get("day_anchors", day)
        return record_from(DayAnchor, data) if data else None

    def put_anchor(self, anchor):
        self._set("day_anchors", anchor.day, asdict(anchor))

    def get_feedback(self, post_id, participant_id):
        data = self._get("feedback", feedback_key(post_id, participant_id))
        return record_from(FeedbackRecord, data) if data else None

    def put_feedback(self, feedback):
        key = feedback_key(feedback.post_id, feedback.participant_id)
        self._set("feedback", key, asdict(feedback))

    def get_report(self, post_id, option, note):
        data = self._get("reports", report_key(post_id, option, note))
        return record_from(ReportRecord, data) if data else None

    def put_report(self, report):
        self._set("reports", report_key(report.post_id, report.option, report.note), asdict(report))

    def get_cache(self, claim_hash):
        data = self._get("factcheck_cache", claim_hash)
        return record_from(CacheEntry, data) if data else None

    def put_cache(self, entry):
        self._set("factcheck_cache", entry.claim_hash, asdict(entry))


class FirestoreStore:
    """`timeout_s` is table 4.9's limit on one Firestore operation (5 s, Settings.store_timeout_s):
    a document's get, set, create and delete and a query's stream are each given it as their
    `timeout`, with a retry of the transient errors that starts no new attempt after the same
    seconds. An operation that does not answer therefore ends at the limit. (The library gives an
    attempt that starts in the limit's last second the whole limit again, so one that first fails
    fast and then hangs can take up to twice the limit.) Without a limit, the client library
    allows a call 60 s and retries it for up to 60 s more. A transaction's begin, commit and
    rollback take no timeout in this library (Transaction._begin, _commit, _rollback pass none),
    so they keep its defaults; the transaction's reads are bounded."""

    def __init__(
        self,
        client=None,
        project: str | None = None,
        prefix: str = "",
        timeout_s: float | None = None,
        database: str | None = None,
    ):
        from google.cloud import firestore

        self._firestore = firestore
        # `database` is the database's id (Settings.firestore_database, C.4); None is the
        # project's default database.
        self.db = client or firestore.Client(project=project or None, database=database)
        self.prefix = prefix
        self.timeout_s = timeout_s
        self._plain = _Access(self, None)

    def _col(self, name: str):
        return self.db.collection(f"{self.prefix}{name}")

    def _bound(self) -> dict:
        """The keyword arguments that hold one call to `timeout_s`, or none without a limit.

        A float timeout alone limits only one attempt's wait: the method's default retry would
        start again for up to 60 s. The retry here takes the transient errors the library's own
        retries take and starts no new attempt once the same seconds have passed; then RetryError,
        or DeadlineExceeded, becomes StoreUnavailable in `_guard`."""
        if self.timeout_s is None:
            return {}
        from google.api_core import retry

        bounded = retry.Retry(
            predicate=retry.if_transient_error,
            initial=0.1,
            maximum=1.0,
            multiplier=1.3,
            timeout=self.timeout_s,
        )
        return {"retry": bounded, "timeout": self.timeout_s}

    def _guard(self, fn: Callable[..., T], *args) -> T:
        from google.api_core import exceptions as gexc

        try:
            return fn(*args)
        except gexc.AlreadyExists as error:
            # Only append_history creates; the key of an entry was taken (4.1.4).
            raise EntryExists(str(error)) from error
        except (
            gexc.Aborted,
            gexc.DeadlineExceeded,
            gexc.ServiceUnavailable,
            gexc.ResourceExhausted,
            gexc.InternalServerError,
            gexc.RetryError,
        ) as error:
            raise StoreUnavailable(str(error)) from error
        except ValueError as error:
            # The client library reports an aborted commit as a ValueError from the Aborted error.
            if isinstance(error.__cause__, gexc.GoogleAPICallError):
                raise StoreUnavailable(str(error)) from error
            raise

    def transaction(self, fn: Callable[[_Access], T]) -> T:
        """Runs `fn` in a transaction, again after ABORTED, MAX_ATTEMPTS times at most; then
        StoreUnavailable, which the API makes a 503 with retry_after (4.2.2).
        """

        @self._firestore.transactional
        def body(tx):
            return fn(_Access(self, tx))

        for attempt in range(MAX_ATTEMPTS):
            try:
                return self._guard(body, self.db.transaction(max_attempts=1))
            except StoreUnavailable as error:
                if not _aborted(error):
                    raise
                if attempt == MAX_ATTEMPTS - 1:
                    message = f"the transaction was aborted {MAX_ATTEMPTS} times"
                    raise StoreUnavailable(message) from error
                time.sleep(_pause(attempt))

    # ---- the same reads and writes outside a transaction: one document each, committed at once

    def get_post(self, post_id):
        return self._guard(self._plain.get_post, post_id)

    def put_post(self, record):
        return self._guard(self._plain.put_post, record)

    def get_vote(self, post_id, uid):
        return self._guard(self._plain.get_vote, post_id, uid)

    def put_vote(self, vote):
        return self._guard(self._plain.put_vote, vote)

    def delete_vote(self, post_id, uid):
        return self._guard(self._plain.delete_vote, post_id, uid)

    def get_user(self, uid):
        return self._guard(self._plain.get_user, uid)

    def put_user(self, user):
        return self._guard(self._plain.put_user, user)

    def put_tombstone(self, tombstone):
        return self._guard(self._plain.put_tombstone, tombstone)

    def get_author(self, handle):
        return self._guard(self._plain.get_author, handle)

    def put_author(self, author):
        return self._guard(self._plain.put_author, author)

    def put_author_tombstone(self, handle):
        return self._guard(self._plain.put_author_tombstone, handle)

    def append_history(self, entry):
        return self._guard(self._plain.append_history, entry)

    def get_entry(self, post_id, seq):
        return self._guard(self._plain.get_entry, post_id, seq)

    def put_entry(self, entry):
        return self._guard(self._plain.put_entry, entry)

    def get_check(self, check_id):
        return self._guard(self._plain.get_check, check_id)

    def put_check(self, check):
        return self._guard(self._plain.put_check, check)

    def get_job(self, job):
        return self._guard(self._plain.get_job, job)

    def put_job(self, registration):
        return self._guard(self._plain.put_job, registration)

    def get_anchor(self, day):
        return self._guard(self._plain.get_anchor, day)

    def put_anchor(self, anchor):
        return self._guard(self._plain.put_anchor, anchor)

    def get_feedback(self, post_id, participant_id):
        return self._guard(self._plain.get_feedback, post_id, participant_id)

    def put_feedback(self, feedback):
        return self._guard(self._plain.put_feedback, feedback)

    def get_report(self, post_id, option, note):
        return self._guard(self._plain.get_report, post_id, option, note)

    def put_report(self, report):
        return self._guard(self._plain.put_report, report)

    def get_cache(self, claim_hash):
        return self._guard(self._plain.get_cache, claim_hash)

    def put_cache(self, entry):
        return self._guard(self._plain.put_cache, entry)

    # ---- queries: equality conditions plus an order, one composite index each (4.1.4)

    def _field(self, name, op, value):
        from google.cloud.firestore_v1.base_query import FieldFilter

        return FieldFilter(name, op, value)

    def _stream(self, query):
        return self._guard(lambda: list(query.stream(**self._bound())))

    def _records(self, cls: type[T], query) -> list[T]:
        return [record_from(cls, _from_doc(d.to_dict())) for d in self._stream(query)]

    def entries_of(self, post_id):
        query = self._col("history").where(filter=self._field("post_id", "==", post_id))
        return self._records(HistoryEntry, query.order_by("seq"))

    def votes_of_post(self, post_id):
        """A post's votes, earliest first (index post_id + cast_at)."""
        return self._guard(self._plain.votes_of_post, post_id)

    def votes_of(self, uid):
        """An account's votes, newest first (index uid + cast_at)."""
        query = self._col("votes").where(filter=self._field("uid", "==", uid))
        return self._records(VoteRecord, query.order_by("cast_at", direction="DESCENDING"))

    def posts_needing_votes(self, limit):
        query = (
            self._col("posts")
            .where(filter=self._field("needs_votes", "==", True))
            .order_by("crowd.n_eff")
            .order_by("post.first_checked_at")
            .limit(limit)
        )
        return self._records(PostRecord, query)

    def posts_due_for_recheck(self, day, limit):
        """Equality and order only (4.1.4), index recheck_active + has_votes + recheck_due: the
        active posts with votes, earliest due first, then those without, up to `limit` together
        (FR-FC-5); a post due after `day` ends its page."""
        due = []
        for has_votes in (True, False):
            if len(due) >= limit:
                break
            query = (
                self._col("posts")
                .where(filter=self._field("recheck_active", "==", True))
                .where(filter=self._field("has_votes", "==", has_votes))
                .order_by("recheck_due")
                .limit(limit - len(due))
            )
            due += due_by(self._records(PostRecord, query), day)
        return due

    def _pending(self):
        return self._col("history").where(filter=self._field("chain_status", "==", "pending"))

    def pending_entries(self, limit):
        """The closed entries waiting for the chain, oldest `at` first, at most `limit` (index
        chain_status + at, table 4.3)."""
        return self._records(HistoryEntry, self._pending().order_by("at").limit(limit))

    def count_pending(self):
        """A count query: Firestore counts the matching documents and returns only the number."""
        found = self._guard(lambda: self._pending().count().get(**self._bound()))
        return int(found[0][0].value)

    def history_on_day(self, day, cause):
        query = (
            self._col("history")
            .where(filter=self._field("day", "==", day))
            .where(filter=self._field("cause", "==", cause))
        )
        return sorted(self._records(HistoryEntry, query), key=lambda e: (e.post_id, e.seq))

    def history_closed_on(self, day):
        """The day's closed entries and the tombstones of erased ones, in (post_key, seq) order:
        the query is on `day` alone (a single-field index), and the day's open entries, which have
        no hash, are left out. The other entry queries need no such care: a tombstone has no
        `post_id`, `cause` or `chain_status`, so their conditions never match one (C.3)."""
        query = self._col("history").where(filter=self._field("day", "==", day))
        found = [history_from(_from_doc(d.to_dict())) for d in self._stream(query)]
        closed = [e for e in found if e.entry_hash is not None]
        return sorted(closed, key=lambda e: (e.post_key, e.seq))

    def unrecorded_anchors(self):
        """The anchors whose root has no transaction yet (equality on `tx_hash`, a single-field
        index), oldest day first."""
        query = self._col("day_anchors").where(filter=self._field("tx_hash", "==", None))
        return sorted(self._records(DayAnchor, query), key=lambda a: a.day)

    def latest_anchor_before(self, day):
        query = (
            self._col("day_anchors")
            .where(filter=self._field("day", "<", day))
            .order_by("day", direction="DESCENDING")
            .limit(1)
        )
        found = self._records(DayAnchor, query)
        return found[0] if found else None

    def first_history_day(self):
        """The earliest `day` in `history`, tombstones included (they keep their day)."""
        query = self._col("history").order_by("day").limit(1)
        found = [d.to_dict()["day"] for d in self._stream(query)]
        return found[0] if found else None

    def all_reports(self):
        """Every document of `reports`: a query on the whole collection, which needs no index."""
        return self._records(ReportRecord, self._col("reports"))

    # ---- removing a post or an author (table 4.4, C.3, UC-12)

    def posts_of_author(self, handle):
        """Equality on `post.author_handle` (a single-field index); the documents' ids, sorted."""
        query = self._col("posts").where(filter=self._field("post.author_handle", "==", handle))
        return sorted(d.id for d in self._stream(query))

    def erase_post(self, post_id, close):
        """One transaction (`_Access.erase`), run again after ABORTED like any other."""
        return self.transaction(lambda tx: tx.erase(post_id, close))

    # ---- rate limits (4.1.7)

    def hit(self, key, per_minute, per_day, now):
        """One transaction on rate_limits/{key}: one read and, unless refused, one write."""

        def count(tx: _Access):
            data = tx._get("rate_limits", key)
            entry = record_from(RateLimitEntry, data) if data else None
            counted, refused = count_hit(entry, key, per_minute, per_day, now)
            if counted is not None:
                tx._set("rate_limits", key, asdict(counted))
            return refused

        return self.transaction(count)

    def delete_expired_rate_limits(self, before, limit):
        """A range on the one field `expires_at`, ordered by it: its single-field index serves
        it, so no composite index. 4.1.4 keeps the request path to equality conditions; this is
        the recheck job's review (UC-15), off that path. Then one delete per record found, on
        the condition that the record was not written since the query read it."""
        query = (
            self._col("rate_limits")
            .where(filter=self._field("expires_at", "<", before))
            .order_by("expires_at")
            .limit(limit)
        )
        return sum(self._guard(self._delete_unchanged, found) for found in self._stream(query))

    def _delete_unchanged(self, found) -> int:
        """Deletes the document `found` was read from unless it was written since (a counter in
        use again), or is gone already: 1 when it deleted it, 0 when it did not."""
        from google.api_core import exceptions as gexc

        unchanged = self.db.write_option(last_update_time=found.update_time)
        try:
            found.reference.delete(option=unchanged, **self._bound())
        except (gexc.FailedPrecondition, gexc.NotFound):
            return 0
        return 1

    # ---- the point repair from point-in-time recovery (4.2.5, tools/repair_from_pitr.py): raw
    # documents, not records, so a document is written back exactly as it was; on Firestore only,
    # since the memory store keeps no past.

    def document_at(self, collection: str, key: str, moment: datetime | None) -> dict | None:
        """The document `collection/key` as it was at `moment`, or as it is now when `moment` is
        None; None when it did not exist. A moment older than an hour must be a whole minute that
        point-in-time recovery still keeps: within the last 7 days and not before the database's
        earliest version (the client's `read_time`). The server refuses any other moment, and
        which error it answers with is not documented: every error of this read is therefore a
        StoreUnavailable that carries the server's words."""
        from google.api_core import exceptions as gexc

        ref = self._col(collection).document(key)
        past = {} if moment is None else {"read_time": moment}
        try:
            snapshot = self._guard(lambda: ref.get(**past, **self._bound()))
        except gexc.GoogleAPICallError as error:
            raise StoreUnavailable(f"{type(error).__name__}: {error}") from error
        return snapshot.to_dict() if snapshot.exists else None

    def write_documents(
        self, documents: list[tuple[str, str, dict, dict]]
    ) -> list[tuple[str, str]]:
        """For a list of (collection, key, data, expected): writes each `data` as the whole
        document `collection/key`, as document_at read it, but only while every one of the
        documents still is its `expected`, the version the caller read and checked. The reads and
        the writes are one transaction, so a write that arrived in between is not overwritten.
        The (collection, key) of the documents that changed: when there is none all were written,
        and otherwise none was."""
        items = [
            (self._col(collection).document(key), expected, data)
            for collection, key, data, expected in documents
        ]
        moved = self.transaction(lambda access: access.replace_documents(items))
        return [documents[position][:2] for position in moved]
