"""The store: the collections of system design 4.1.4, behind one interface with two implementations.

Documents have deterministic keys, so writes are idempotent and two business rules are properties of
the
structure itself: one vote per account per post (`votes/{post_id}__{uid}`) and one record per post
(`posts/{post_id}`). Posts carry the vote totals, never the voters; votes and history grow without
bound, so
they are collections of their own. `MemoryStore` is for development and tests;
`firestore_store.FirestoreStore`
is the hosted one. Both run a transaction as a function, so that it can be retried on contention.

A store that cannot answer raises StoreUnavailable: table 4.9's one dependency that never degrades,
which the
API turns into 503 with a Retry-After for the client.
"""

import copy
import secrets
import threading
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
    # Always ready: the reasons come with the score (4.1.5). Kept because the contract (v1.4)
    # still carries the field.
    reasons_status: str = "ready"
    # FR-CL-7, FR-CL-8: counts and reports, with no account or IP (NFR-PR-1).
    helpful: dict[str, int] = field(default_factory=lambda: {"helpful": 0, "not_helpful": 0})
    reports: list[dict] = field(default_factory=list)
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
    """users/{uid}; `right` and `wrong` are the Beta reputation's r and s (F7)."""

    uid: str
    email: str
    display_name: str | None
    photo_url: str | None
    created_at: str
    right: int = 0
    wrong: int = 0


@dataclass
class AuthorRecord:
    """authors/{handle}: how fact-checks rated the author's posts (FR-MS-6, NFR-PR-4)."""

    handle: str
    right: int = 0
    wrong: int = 0
    true_count: int = 0
    false_count: int = 0
    removed: bool = False


def new_post_key() -> str:
    return secrets.token_hex(32)


def vote_key(post_id: str, uid: str) -> str:
    return f"{post_id}__{uid}"


def history_key(post_id: str, seq: int) -> str:
    return f"{post_id}__{seq}"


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


class _MemoryTransaction:
    """Reads come from the store; writes are kept back and applied when the function returns,
    so a function that raises writes nothing, as in Firestore (and reads see no pending write,
    which is why every transaction reads first).
    """

    def __init__(self, store):
        self._store = store
        self._writes: list[Callable[[], None]] = []

    def __getattr__(self, name):
        method = getattr(self._store, name)
        if not name.startswith(("put_", "delete_")):
            return method

        def later(*args):
            kept = copy.deepcopy(args)
            self._writes.append(lambda: method(*kept))

        return later

    def commit(self):
        for write in self._writes:
            write()


class MemoryStore:
    """Every collection as a dict; a transaction runs under the store's lock and writes last."""

    def __init__(self):
        self.posts: dict[str, PostRecord] = {}
        self.votes: dict[str, VoteRecord] = {}
        self.users: dict[str, UserRecord] = {}
        self.authors: dict[str, AuthorRecord] = {}
        self.history: dict[str, dict] = {}
        self.checks: dict[str, dict] = {}
        self.registrations: dict[str, dict] = {}
        self.day_anchors: dict[str, dict] = {}
        self.chain_batches: dict[str, dict] = {}
        self._lock = threading.RLock()

    def run(self, fn: Callable[[Transaction], T]) -> T:
        with self._lock:
            transaction = _MemoryTransaction(self)
            result = fn(transaction)
            transaction.commit()
            return result

    # ---- posts

    def get_post(self, post_id: str) -> PostRecord | None:
        with self._lock:
            record = self.posts.get(post_id)
            return copy.deepcopy(record) if record else None

    def put_post(self, record: PostRecord) -> None:
        with self._lock:
            self.posts[record.post["post_id"]] = copy.deepcopy(record)

    def all_posts(self) -> list[PostRecord]:
        with self._lock:
            return [copy.deepcopy(r) for r in self.posts.values()]

    def posts_needing_votes(self, limit: int) -> list[PostRecord]:
        with self._lock:
            posts = [r for r in self.posts.values() if r.needs_votes]
            posts.sort(key=lambda r: ((r.crowd or {}).get("n_eff", 0), r.post["first_checked_at"]))
            return [copy.deepcopy(r) for r in posts[:limit]]

    def posts_due_for_recheck(self, today: str, limit: int) -> list[PostRecord]:
        with self._lock:
            posts = [
                r
                for r in self.posts.values()
                if r.recheck_active and (r.recheck_due or "") <= today
            ]
            posts.sort(key=lambda r: r.recheck_due or "")
            return [copy.deepcopy(r) for r in posts[:limit]]

    # ---- votes

    def get_vote(self, post_id: str, uid: str) -> VoteRecord | None:
        with self._lock:
            vote = self.votes.get(vote_key(post_id, uid))
            return copy.deepcopy(vote) if vote else None

    def put_vote(self, vote: VoteRecord) -> None:
        with self._lock:
            key = (
                vote_key(vote.post_id, vote.uid)
                if vote.uid
                else f"{vote.post_id}__deleted_{secrets.token_hex(8)}"
            )
            self.votes[key] = copy.deepcopy(vote)

    def votes_of_post(self, post_id: str) -> list[VoteRecord]:
        with self._lock:
            return [copy.deepcopy(v) for v in self.votes.values() if v.post_id == post_id]

    def votes_of_user(self, uid: str) -> list[VoteRecord]:
        with self._lock:
            return [copy.deepcopy(v) for v in self.votes.values() if v.uid == uid]

    def anonymise_votes(self, uid: str) -> int:
        """FR-HS-5: the votes stay, under random keys and without the account; the totals on the
        posts do not move.
        """
        with self._lock:
            own = [(k, v) for k, v in self.votes.items() if v.uid == uid]
            for key, vote in own:
                del self.votes[key]
                self.put_vote(VoteRecord(**{**vote.__dict__, "uid": None, "anonymised": True}))
            return len(own)

    # ---- users and authors

    def get_user(self, uid: str) -> UserRecord | None:
        with self._lock:
            user = self.users.get(uid)
            return copy.deepcopy(user) if user else None

    def put_user(self, user: UserRecord) -> None:
        with self._lock:
            self.users[user.uid] = copy.deepcopy(user)

    def delete_user(self, uid: str) -> None:
        with self._lock:
            self.users.pop(uid, None)

    def get_author(self, handle: str) -> AuthorRecord | None:
        with self._lock:
            author = self.authors.get(handle)
            return copy.deepcopy(author) if author else None

    def put_author(self, author: AuthorRecord) -> None:
        with self._lock:
            self.authors[author.handle] = copy.deepcopy(author)

    # ---- history

    def get_history_entry(self, post_id: str, seq: int) -> dict | None:
        with self._lock:
            entry = self.history.get(history_key(post_id, seq))
            return copy.deepcopy(entry) if entry else None

    def put_history_entry(self, entry: dict) -> None:
        with self._lock:
            self.history[history_key(entry["post_id"], entry["seq"])] = copy.deepcopy(entry)

    def history_of(self, post_id: str) -> list[dict]:
        with self._lock:
            entries = [e for e in self.history.values() if e["post_id"] == post_id]
            return sorted((copy.deepcopy(e) for e in entries), key=lambda e: e["seq"])

    def pending_history(self, causes: tuple[str, ...]) -> list[dict]:
        with self._lock:
            return [
                copy.deepcopy(e)
                for e in self.history.values()
                if e["chain_status"] == "pending" and e["cause"] in causes
            ]

    def history_on_day(self, day: str, cause: str) -> list[dict]:
        with self._lock:
            found = [e for e in self.history.values() if e["day"] == day and e["cause"] == cause]
            return sorted((copy.deepcopy(e) for e in found), key=lambda e: (e["post_id"], e["seq"]))

    def history_closed_on(self, day: str) -> list[dict]:
        """The leaves a day adds to the Merkle log, in its order: (post_key, seq) (4.2.4)."""
        with self._lock:
            found = [e for e in self.history.values() if e.get("closed_day") == day]
            return sorted(
                (copy.deepcopy(e) for e in found), key=lambda e: (e["post_key"], e["seq"])
            )

    # ---- the chain: day anchors and batches

    def get_day_anchor(self, day: str) -> dict | None:
        with self._lock:
            anchor = self.day_anchors.get(day)
            return copy.deepcopy(anchor) if anchor else None

    def put_day_anchor(self, anchor: dict) -> None:
        with self._lock:
            self.day_anchors[anchor["day"]] = copy.deepcopy(anchor)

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

    def latest_anchor_before(self, day: str) -> dict | None:
        with self._lock:
            days = [d for d in self.day_anchors if d < day]
            return copy.deepcopy(self.day_anchors[max(days)]) if days else None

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
