"""«for tests» MemoryStore (figure 4.5): the Store interface in one process, for development and
the tests, held to the same contract tests as FirestoreStore (4.3).

Like Firestore, it keeps documents, not objects: a record is written as the dictionary of its
fields and read back through `record_from`, so a document that lacks a field or has one the record
does not know reads the same way in both stores."""

import copy
import secrets
import threading
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from typing import TypeVar

from .store import (
    AuthorRecord,
    CacheEntry,
    DayAnchor,
    EntryExists,
    FeedbackRecord,
    HistoryEntry,
    PostRecord,
    RateLimitEntry,
    Refused,
    ReportRecord,
    Transaction,
    UserRecord,
    VoteRecord,
    count_hit,
    due_by,
    feedback_key,
    history_key,
    record_from,
    report_key,
    vote_key,
)

T = TypeVar("T")


class _MemoryTransaction:
    """Reads come from the store; writes are kept back and applied when the function returns,
    so a function that raises writes nothing, as in Firestore (and reads see no pending write,
    which is why every transaction reads first).
    """

    def __init__(self, store):
        self._store = store
        self._writes: list[Callable[[], None]] = []
        self._created: list[str] = []

    def __getattr__(self, name):
        method = getattr(self._store, name)
        if not name.startswith(("put_", "delete_", "append_")):
            return method

        def later(*args):
            kept = copy.deepcopy(args)
            if name == "append_history":
                self._created.append(history_key(kept[0].post_id, kept[0].seq))
            self._writes.append(lambda: method(*kept))

        return later

    def commit(self):
        # A create whose key is taken fails the whole transaction before anything is written.
        taken = [key for key in self._created if key in self._store.history]
        if taken or len(set(self._created)) < len(self._created):
            raise EntryExists(", ".join(taken) or "the same entry twice")
        for write in self._writes:
            write()


class MemoryStore:
    """Every collection as a dict of documents; a transaction runs under the store's lock and
    writes last."""

    def __init__(self):
        self.posts: dict[str, dict] = {}
        self.votes: dict[str, dict] = {}
        self.users: dict[str, dict] = {}
        self.authors: dict[str, dict] = {}
        self.history: dict[str, dict] = {}
        self.checks: dict[str, dict] = {}
        self.registrations: dict[str, dict] = {}
        self.day_anchors: dict[str, dict] = {}
        self.chain_batches: dict[str, dict] = {}
        self.feedback: dict[str, dict] = {}
        self.reports: dict[str, dict] = {}
        self.rate_limits: dict[str, dict] = {}
        self.factcheck_cache: dict[str, dict] = {}
        self._lock = threading.RLock()

    def transaction(self, fn: Callable[[Transaction], T]) -> T:
        with self._lock:
            transaction = _MemoryTransaction(self)
            result = fn(transaction)
            transaction.commit()
            return result

    @staticmethod
    def _read(cls: type[T], data: dict | None) -> T | None:
        return record_from(cls, copy.deepcopy(data)) if data is not None else None

    # ---- posts

    def get_post(self, post_id: str) -> PostRecord | None:
        with self._lock:
            return self._read(PostRecord, self.posts.get(post_id))

    def put_post(self, record: PostRecord) -> None:
        with self._lock:
            self.posts[record.post["post_id"]] = asdict(record)

    def posts_needing_votes(self, limit: int) -> list[PostRecord]:
        with self._lock:
            posts = [self._read(PostRecord, d) for d in self.posts.values() if d.get("needs_votes")]
            posts.sort(key=lambda r: ((r.crowd or {}).get("n_eff", 0), r.post["first_checked_at"]))
            return posts[:limit]

    def posts_due_for_recheck(self, day: str, limit: int) -> list[PostRecord]:
        """The same two pages as FirestoreStore's: with votes first, then without (FR-FC-5)."""
        with self._lock:
            due: list[PostRecord] = []
            for has_votes in (True, False):
                if len(due) >= limit:
                    break
                page = sorted(
                    (
                        self._read(PostRecord, d)
                        for d in self.posts.values()
                        if d.get("recheck_active") and d.get("has_votes", False) == has_votes
                    ),
                    key=lambda r: r.recheck_due or "",
                )
                due += due_by(page[: limit - len(due)], day)
            return due

    # ---- votes

    def get_vote(self, post_id: str, uid: str) -> VoteRecord | None:
        with self._lock:
            return self._read(VoteRecord, self.votes.get(vote_key(post_id, uid)))

    def put_vote(self, vote: VoteRecord) -> None:
        with self._lock:
            key = (
                vote_key(vote.post_id, vote.uid)
                if vote.uid
                else f"{vote.post_id}__deleted_{secrets.token_hex(8)}"
            )
            self.votes[key] = asdict(vote)

    def votes_of_post(self, post_id: str) -> list[VoteRecord]:
        """A post's votes, earliest first (index post_id + cast_at)."""
        with self._lock:
            votes = [
                self._read(VoteRecord, d) for d in self.votes.values() if d["post_id"] == post_id
            ]
            return sorted(votes, key=lambda v: v.cast_at)

    def votes_of(self, uid: str) -> list[VoteRecord]:
        """An account's votes, newest first (index uid + cast_at)."""
        with self._lock:
            votes = [self._read(VoteRecord, d) for d in self.votes.values() if d["uid"] == uid]
            return sorted(votes, key=lambda v: v.cast_at, reverse=True)

    def anonymise_votes(self, uid: str) -> int:
        """FR-HS-5: the votes stay, under random keys and without the account; the totals on the
        posts do not move.
        """
        with self._lock:
            own = [(k, d) for k, d in self.votes.items() if d["uid"] == uid]
            for key, vote in own:
                del self.votes[key]
                anonymous = self._read(VoteRecord, {**vote, "uid": None, "anonymised": True})
                self.put_vote(anonymous)
            return len(own)

    # ---- users and authors

    def get_user(self, uid: str) -> UserRecord | None:
        with self._lock:
            return self._read(UserRecord, self.users.get(uid))

    def put_user(self, user: UserRecord) -> None:
        with self._lock:
            self.users[user.uid] = asdict(user)

    def delete_user(self, uid: str) -> None:
        with self._lock:
            self.users.pop(uid, None)

    def get_author(self, handle: str) -> AuthorRecord | None:
        with self._lock:
            return self._read(AuthorRecord, self.authors.get(handle))

    def put_author(self, author: AuthorRecord) -> None:
        with self._lock:
            self.authors[author.handle] = asdict(author)

    # ---- feedback and reports (FR-CL-7, FR-CL-8)

    def get_feedback(self, post_id: str, participant_id: str) -> FeedbackRecord | None:
        with self._lock:
            return self._read(
                FeedbackRecord, self.feedback.get(feedback_key(post_id, participant_id))
            )

    def put_feedback(self, feedback: FeedbackRecord) -> None:
        with self._lock:
            self.feedback[feedback_key(feedback.post_id, feedback.participant_id)] = asdict(
                feedback
            )

    def get_report(self, post_id: str, option: str, note: str) -> ReportRecord | None:
        with self._lock:
            return self._read(ReportRecord, self.reports.get(report_key(post_id, option, note)))

    def put_report(self, report: ReportRecord) -> None:
        with self._lock:
            self.reports[report_key(report.post_id, report.option, report.note)] = asdict(report)

    # ---- the fact-check cache (figure 4.3, FR-FC-4)

    def get_cache(self, claim_hash: str) -> CacheEntry | None:
        with self._lock:
            return self._read(CacheEntry, self.factcheck_cache.get(claim_hash))

    def put_cache(self, entry: CacheEntry) -> None:
        with self._lock:
            self.factcheck_cache[entry.claim_hash] = asdict(entry)

    # ---- history

    def _entries(self, keep: Callable[[dict], bool]) -> list[HistoryEntry]:
        return [self._read(HistoryEntry, e) for e in self.history.values() if keep(e)]

    def append_history(self, entry: HistoryEntry) -> None:
        with self._lock:
            key = history_key(entry.post_id, entry.seq)
            if key in self.history:
                raise EntryExists(key)
            self.history[key] = asdict(entry)

    def get_entry(self, post_id: str, seq: int) -> HistoryEntry | None:
        with self._lock:
            return self._read(HistoryEntry, self.history.get(history_key(post_id, seq)))

    def put_entry(self, entry: HistoryEntry) -> None:
        with self._lock:
            self.history[history_key(entry.post_id, entry.seq)] = asdict(entry)

    def entries_of(self, post_id: str) -> list[HistoryEntry]:
        with self._lock:
            return sorted(self._entries(lambda e: e["post_id"] == post_id), key=lambda e: e.seq)

    def pending_history(self, causes: tuple[str, ...]) -> list[HistoryEntry]:
        with self._lock:
            return self._entries(lambda e: e["chain_status"] == "pending" and e["cause"] in causes)

    def history_on_day(self, day: str, cause: str) -> list[HistoryEntry]:
        with self._lock:
            found = self._entries(lambda e: e["day"] == day and e["cause"] == cause)
            return sorted(found, key=lambda e: (e.post_id, e.seq))

    def history_closed_on(self, day: str) -> list[HistoryEntry]:
        """The leaves a day adds to the Merkle log, in its order: (post_key, seq) (4.2.4)."""
        with self._lock:
            found = self._entries(lambda e: e.get("closed_day") == day)
            return sorted(found, key=lambda e: (e.post_key, e.seq))

    # ---- the chain: day anchors and batches

    def get_anchor(self, day: str) -> DayAnchor | None:
        with self._lock:
            return self._read(DayAnchor, self.day_anchors.get(day))

    def put_anchor(self, anchor: DayAnchor) -> None:
        with self._lock:
            self.day_anchors[anchor.day] = asdict(anchor)

    def get_chain_batch(self, batch_id: str) -> dict | None:
        with self._lock:
            batch = self.chain_batches.get(batch_id)
            return copy.deepcopy(batch) if batch else None

    def put_chain_batch(self, batch: dict) -> None:
        with self._lock:
            self.chain_batches[batch["batch_id"]] = copy.deepcopy(batch)

    def unfinished_chain_batches(self) -> list[dict]:
        with self._lock:
            found = [b for b in self.chain_batches.values() if b["status"] in ("signed", "sent")]
            return sorted((copy.deepcopy(b) for b in found), key=lambda b: b["created_at"])

    def latest_anchor_before(self, day: str) -> DayAnchor | None:
        with self._lock:
            days = [d for d in self.day_anchors if d < day]
            return self._read(DayAnchor, self.day_anchors[max(days)]) if days else None

    def first_history_day(self) -> str | None:
        with self._lock:
            return min((e["day"] for e in self.history.values()), default=None)

    # ---- checks and registrations

    def get_check(self, check_id: str) -> dict | None:
        with self._lock:
            check = self.checks.get(check_id)
            return copy.deepcopy(check) if check else None

    def put_check(self, check: dict) -> None:
        with self._lock:
            self.checks[check["check_id"]] = copy.deepcopy(check)

    def get_registration(self, key: str) -> dict | None:
        with self._lock:
            registration = self.registrations.get(key)
            return copy.deepcopy(registration) if registration else None

    def put_registration(self, key: str, registration: dict) -> None:
        with self._lock:
            self.registrations[key] = copy.deepcopy(registration)

    def delete_registration(self, key: str) -> None:
        with self._lock:
            self.registrations.pop(key, None)

    # ---- rate limits (4.1.7)

    def hit(self, key: str, per_minute: int, per_day: int | None, now: datetime) -> Refused | None:
        """One read and, unless refused, one write, under the store's lock."""
        with self._lock:
            entry = self._read(RateLimitEntry, self.rate_limits.get(key))
            counted, refused = count_hit(entry, key, per_minute, per_day, now)
            if counted is not None:
                self.rate_limits[key] = asdict(counted)
            return refused
