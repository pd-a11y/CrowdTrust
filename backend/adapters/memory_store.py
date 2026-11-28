"""«for tests» MemoryStore (figure 4.5): the Store interface in one process, for development and
the tests, held to the same contract tests as FirestoreStore (4.3)."""

import copy
import secrets
import threading
from collections.abc import Callable
from typing import TypeVar

from .store import (
    AuthorRecord,
    PostRecord,
    Transaction,
    UserRecord,
    VoteRecord,
    history_key,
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
