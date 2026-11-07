"""Posts, votes, users and checks, in memory. A persistent store implements the same methods.

A store that cannot answer raises StoreUnavailable: table 4.9's one dependency that never degrades,
which
the API turns into 503 with a Retry-After for the client.
"""

import threading
from contextlib import contextmanager
from dataclasses import dataclass, field


class StoreUnavailable(Exception):
    """The store did not answer (Firestore unavailable, exhausted or the transaction aborted five
    times).
    """


@dataclass
class VoteRecord:
    choice: str
    weight: float
    cast_at: str


@dataclass
class PostRecord:
    post: dict
    gate: dict
    machine: dict | None = None
    # The source and content reasons; empty while the explanation is pending or unavailable.
    items: list[dict] = field(default_factory=list)
    fact_check: dict | None = None
    votes: dict[str, VoteRecord] = field(default_factory=dict)
    score: dict | None = None
    crowd: dict | None = None
    history: list[dict] = field(default_factory=list)
    reasons_status: str = "ready"
    # FR-CL-7, FR-CL-8: counts and reports, with no account or IP (NFR-PR-1).
    helpful: dict[str, int] = field(default_factory=lambda: {"helpful": 0, "not_helpful": 0})
    reports: list[dict] = field(default_factory=list)


@dataclass
class UserRecord:
    uid: str
    email: str
    display_name: str | None
    photo_url: str | None
    created_at: str
    right: int = 0
    wrong: int = 0


class MemoryStore:
    def __init__(self):
        self.posts: dict[str, PostRecord] = {}
        self.users: dict[str, UserRecord] = {}
        self.checks: dict[str, dict] = {}
        self._lock = threading.RLock()

    @contextmanager
    def transaction(self):
        """A vote, its new score and the day's history entry save together."""
        with self._lock:
            yield self

    def get_post(self, post_id: str) -> PostRecord | None:
        return self.posts.get(post_id)

    def put_post(self, record: PostRecord) -> None:
        self.posts[record.post["post_id"]] = record

    def all_posts(self) -> list[PostRecord]:
        return list(self.posts.values())

    def get_user(self, uid: str) -> UserRecord | None:
        return self.users.get(uid)

    def put_user(self, user: UserRecord) -> None:
        self.users[user.uid] = user

    def delete_user(self, uid: str) -> None:
        self.users.pop(uid, None)

    def get_check(self, check_id: str) -> dict | None:
        return self.checks.get(check_id)

    def put_check(self, check: dict) -> None:
        self.checks[check["check_id"]] = check
