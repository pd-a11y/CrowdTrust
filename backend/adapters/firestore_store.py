"""The hosted store: the collections of system design 4.1.4 in Firestore, behind the same
interface as MemoryStore.

A transaction runs as a function, and runs again when Firestore aborts its commit because another
transaction changed what it read (ABORTED): five attempts at most, with a short pause between
them; every read in it comes before the first write. Anything Firestore cannot do in time becomes
StoreUnavailable, which the API turns into 503 with Retry-After 1 (table 4.9). The security rules
deny every client read and write (NFR-SC-3); only the service, through the Admin credentials,
reaches the database.

Collections (prefixed in tests, so each test has its own): posts, votes, users, authors, history,
checks (which also holds the registrations of running checks and jobs, `running__<key>`, with a
TTL on `expires_at`), day_anchors, chain_batches, feedback and reports (with a TTL on
`expires_at`). A document is read through `record_from`, so one written by an older or a newer
version of the service still reads (4.1.4).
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
    FeedbackRecord,
    PostRecord,
    ReportRecord,
    StoreUnavailable,
    UserRecord,
    VoteRecord,
    feedback_key,
    history_key,
    record_from,
    report_key,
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

DIRECT = (
    "get_post",
    "put_post",
    "get_vote",
    "put_vote",
    "get_user",
    "put_user",
    "delete_user",
    "get_author",
    "put_author",
    "get_history_entry",
    "put_history_entry",
    "get_check",
    "put_check",
    "get_registration",
    "put_registration",
    "delete_registration",
    "get_day_anchor",
    "put_day_anchor",
    "get_chain_batch",
    "put_chain_batch",
    "get_feedback",
    "put_feedback",
    "get_report",
    "put_report",
)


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

    def _get(self, collection: str, key: str) -> dict | None:
        ref = self._store._col(collection).document(key)
        snapshot = ref.get(transaction=self._tx) if self._tx is not None else ref.get()
        return _from_doc(snapshot.to_dict()) if snapshot.exists else None

    def _set(self, collection: str, key: str, data: dict) -> None:
        ref = self._store._col(collection).document(key)
        if self._tx is not None:
            self._tx.set(ref, _to_doc(data))
        else:
            ref.set(_to_doc(data))

    def _delete(self, collection: str, key: str) -> None:
        ref = self._store._col(collection).document(key)
        if self._tx is not None:
            self._tx.delete(ref)
        else:
            ref.delete()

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

    def get_user(self, uid):
        data = self._get("users", uid)
        return record_from(UserRecord, data) if data else None

    def put_user(self, user):
        self._set("users", user.uid, asdict(user))

    def delete_user(self, uid):
        self._delete("users", uid)

    def get_author(self, handle):
        data = self._get("authors", handle)
        return record_from(AuthorRecord, data) if data else None

    def put_author(self, author):
        self._set("authors", author.handle, asdict(author))

    def get_history_entry(self, post_id, seq):
        return self._get("history", history_key(post_id, seq))

    def put_history_entry(self, entry):
        self._set("history", history_key(entry["post_id"], entry["seq"]), entry)

    def get_check(self, check_id):
        return self._get("checks", check_id)

    def put_check(self, check):
        self._set("checks", check["check_id"], check)

    def get_registration(self, key):
        return self._get("checks", REGISTRATION + key)

    def put_registration(self, key, registration):
        self._set("checks", REGISTRATION + key, registration)

    def delete_registration(self, key):
        self._delete("checks", REGISTRATION + key)

    def get_day_anchor(self, day):
        return self._get("day_anchors", day)

    def put_day_anchor(self, anchor):
        self._set("day_anchors", anchor["day"], anchor)

    def get_chain_batch(self, batch_id):
        return self._get("chain_batches", batch_id)

    def put_chain_batch(self, batch):
        self._set("chain_batches", batch["batch_id"], batch)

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


class FirestoreStore:
    def __init__(self, client=None, project: str | None = None, prefix: str = ""):
        from google.cloud import firestore

        self._firestore = firestore
        self.db = client or firestore.Client(project=project or None)
        self.prefix = prefix

    def _col(self, name: str):
        return self.db.collection(f"{self.prefix}{name}")

    def _guard(self, fn: Callable[..., T], *args) -> T:
        from google.api_core import exceptions as gexc

        try:
            return fn(*args)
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

    def run(self, fn: Callable[[_Access], T]) -> T:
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

    def __getattr__(self, name):
        """The same reads and writes outside a transaction: one document each, committed at once."""
        if name in DIRECT:
            method = getattr(_Access(self, None), name)
            return lambda *args, **kwargs: self._guard(lambda: method(*args, **kwargs))
        raise AttributeError(name)

    # ---- queries: equality conditions plus an order, one composite index each (4.1.4)

    def _field(self, name, op, value):
        from google.cloud.firestore_v1.base_query import FieldFilter

        return FieldFilter(name, op, value)

    def _stream(self, query):
        return self._guard(lambda: list(query.stream()))

    def history_of(self, post_id):
        query = self._col("history").where(filter=self._field("post_id", "==", post_id))
        return [_from_doc(d.to_dict()) for d in self._stream(query.order_by("seq"))]

    def votes_of_post(self, post_id):
        query = self._col("votes").where(filter=self._field("post_id", "==", post_id))
        return [record_from(VoteRecord, _from_doc(d.to_dict())) for d in self._stream(query)]

    def votes_of_user(self, uid):
        query = self._col("votes").where(filter=self._field("uid", "==", uid))
        return [record_from(VoteRecord, _from_doc(d.to_dict())) for d in self._stream(query)]

    def anonymise_votes(self, uid):
        """FR-HS-5: each vote is rewritten under a random key without the account, in its own
        transaction.
        """
        docs = self._stream(self._col("votes").where(filter=self._field("uid", "==", uid)))
        for doc in docs:
            vote = record_from(VoteRecord, _from_doc(doc.to_dict()))

            def rewrite(tx, doc_id=doc.id, vote=vote):
                tx.put_vote(VoteRecord(**{**asdict(vote), "uid": None, "anonymised": True}))
                tx._delete("votes", doc_id)

            self.run(rewrite)
        return len(docs)

    def posts_needing_votes(self, limit):
        query = (
            self._col("posts")
            .where(filter=self._field("needs_votes", "==", True))
            .order_by("crowd.n_eff")
            .order_by("post.first_checked_at")
            .limit(limit)
        )
        return [record_from(PostRecord, _from_doc(d.to_dict())) for d in self._stream(query)]

    def posts_due_for_recheck(self, today, limit):
        query = (
            self._col("posts")
            .where(filter=self._field("recheck_active", "==", True))
            .order_by("recheck_due")
            .limit(limit)
        )
        posts = [record_from(PostRecord, _from_doc(d.to_dict())) for d in self._stream(query)]
        return [p for p in posts if (p.recheck_due or "") <= today]

    def pending_history(self, causes):
        query = (
            self._col("history")
            .where(filter=self._field("chain_status", "==", "pending"))
            .where(filter=self._field("cause", "in", list(causes)))
        )
        return [_from_doc(d.to_dict()) for d in self._stream(query)]

    def history_on_day(self, day, cause):
        query = (
            self._col("history")
            .where(filter=self._field("day", "==", day))
            .where(filter=self._field("cause", "==", cause))
        )
        entries = [_from_doc(d.to_dict()) for d in self._stream(query)]
        return sorted(entries, key=lambda e: (e["post_id"], e["seq"]))

    def history_closed_on(self, day):
        query = self._col("history").where(filter=self._field("closed_day", "==", day))
        entries = [_from_doc(d.to_dict()) for d in self._stream(query)]
        return sorted(entries, key=lambda e: (e["post_key"], e["seq"]))

    def unfinished_chain_batches(self):
        query = self._col("chain_batches").where(
            filter=self._field("status", "in", ["signed", "sent"])
        )
        batches = [_from_doc(d.to_dict()) for d in self._stream(query)]
        return sorted(batches, key=lambda b: b["created_at"])

    def latest_anchor_before(self, day):
        query = (
            self._col("day_anchors")
            .where(filter=self._field("day", "<", day))
            .order_by("day", direction="DESCENDING")
            .limit(1)
        )
        found = [_from_doc(d.to_dict()) for d in self._stream(query)]
        return found[0] if found else None

    def first_history_day(self):
        query = self._col("history").order_by("day").limit(1)
        found = [d.to_dict()["day"] for d in self._stream(query)]
        return found[0] if found else None

    def all_posts(self):
        return [
            record_from(PostRecord, _from_doc(d.to_dict()))
            for d in self._stream(self._col("posts"))
        ]
