"""Table 4.9: one Firestore operation has five seconds. Without Firestore: a stand-in for the client
library's objects records the `timeout` (and the retry) each call of FirestoreStore was given."""

import pytest

from backend.adapters.firestore_store import FirestoreStore, _Access
from backend.adapters.store import JobRegistration, VoteRecord
from backend.settings import Settings

from .test_store import entry, post


class Snapshot:
    exists = False

    def to_dict(self):
        return {}


class Ref:
    def __init__(self, calls):
        self.calls = calls

    def get(self, **kwargs):
        self.calls.append(("get", kwargs))
        return Snapshot()

    def set(self, data, **kwargs):
        self.calls.append(("set", kwargs))

    def create(self, data, **kwargs):
        self.calls.append(("create", kwargs))

    def delete(self, **kwargs):
        self.calls.append(("delete", kwargs))


class Collection:
    """A collection and the query built on it: where, order_by and limit return the query."""

    def __init__(self, calls):
        self.calls = calls

    def document(self, key):
        return Ref(self.calls)

    def where(self, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def limit(self, n):
        return self

    def stream(self, **kwargs):
        self.calls.append(("stream", kwargs))
        return iter(())

    def count(self):
        return Count(self.calls)


class Count:
    """A count query: one call, which answers one aggregation result."""

    def __init__(self, calls):
        self.calls = calls

    def get(self, **kwargs):
        self.calls.append(("count", kwargs))
        return [[CountResult()]]


class CountResult:
    value = 0


class Client:
    def __init__(self):
        self.calls = []

    def collection(self, name):
        return Collection(self.calls)


class Transaction:
    """A transaction keeps its writes until the commit: no call of their own, so no timeout."""

    def __init__(self, calls):
        self.calls = calls

    def set(self, ref, data):
        self.calls.append(("tx.set", {}))

    def create(self, ref, data):
        self.calls.append(("tx.create", {}))

    def delete(self, ref):
        self.calls.append(("tx.delete", {}))


LIMIT = Settings().store_timeout_s


def store():
    return FirestoreStore(client=Client(), timeout_s=LIMIT)


def bounded(kwargs):
    """The call was given the limit as its timeout, and a retry that ends at the same moment."""
    return kwargs["timeout"] == LIMIT and kwargs["retry"].timeout == LIMIT


def test_the_limit_is_five_seconds():
    assert LIMIT == 5.0


def vote():
    return VoteRecord("x:1", "alice", "real", 200, "2026-10-12T08:30:00Z")


@pytest.mark.parametrize(
    "kind, call",
    [
        ("get", lambda s: s.get_post("x:1")),
        ("set", lambda s: s.put_post(post("x:1"))),
        ("set", lambda s: s.put_vote(vote())),
        ("create", lambda s: s.append_history(entry("x:1", 1))),
        ("delete", lambda s: s.delete_vote("x:1", "alice")),
        ("get", lambda s: s.get_job("chain")),
        ("set", lambda s: s.put_job(JobRegistration("chain"))),
        ("stream", lambda s: s.votes_of_post("x:1")),
        ("stream", lambda s: s.posts_needing_votes(20)),
        ("stream", lambda s: s.posts_due_for_recheck("2026-10-12", 200)),
        ("stream", lambda s: s.pending_entries(100)),
        ("stream", lambda s: s.history_closed_on("2026-10-12")),
        ("stream", lambda s: s.unrecorded_anchors()),
        ("count", lambda s: s.count_pending()),
        ("stream", lambda s: s.posts_of_author("a")),
        ("set", lambda s: s.put_author_tombstone("a")),
    ],
)
def test_each_call_outside_a_transaction_has_the_limit(kind, call):
    s = store()
    call(s)
    assert s.db.calls, "no call reached the client"
    for made, kwargs in s.db.calls:
        assert made == kind
        assert bounded(kwargs), kwargs


def test_a_read_in_a_transaction_has_the_limit_and_its_writes_wait_for_the_commit():
    s = store()
    tx = Transaction(s.db.calls)
    access = _Access(s, tx)
    access.get_post("x:1")
    access.put_post(post("x:1"))
    access.append_history(entry("x:1", 1))
    access.delete_vote("x:1", "alice")
    (read, kwargs), *writes = s.db.calls
    assert read == "get" and kwargs["transaction"] is tx and bounded(kwargs)
    assert [made for made, _ in writes] == ["tx.set", "tx.create", "tx.delete"]


def test_a_query_in_a_transaction_runs_in_it_and_has_the_limit():
    """The settlement reads a post's votes inside the verdict's transaction (4.2.2): the query is
    given the transaction and, like every other read, the store's limit."""
    s = store()
    tx = Transaction(s.db.calls)
    assert _Access(s, tx).votes_of_post("x:1") == []
    [(made, kwargs)] = s.db.calls
    assert made == "stream" and kwargs["transaction"] is tx and bounded(kwargs)


class Found(Snapshot):
    exists = True


class FoundRef(Ref):
    """A document that exists, so the erasure goes on to its queries."""

    def get(self, **kwargs):
        self.calls.append(("get", kwargs))
        return Found()


class FoundCollection(Collection):
    def document(self, key):
        return FoundRef(self.calls)


def test_the_erasures_reads_run_in_its_transaction_and_have_the_limit():
    """UC-12: erasing a post reads the post and queries its entries and its votes inside the one
    transaction; each read has the store's limit, and its writes wait for the commit."""
    s = store()
    s.db.collection = lambda name: FoundCollection(s.db.calls)
    tx = Transaction(s.db.calls)
    assert _Access(s, tx).erase("x:1", lambda e: e) == 0
    reads = [(made, kwargs) for made, kwargs in s.db.calls if not made.startswith("tx.")]
    assert [made for made, _ in reads] == ["get", "stream", "stream"]
    for _, kwargs in reads:
        assert kwargs["transaction"] is tx and bounded(kwargs)
    assert [made for made, _ in s.db.calls if made.startswith("tx.")] == ["tx.delete"]


def test_without_a_limit_the_library_keeps_its_defaults():
    s = FirestoreStore(client=Client())
    s.get_post("x:1")
    s.put_post(post("x:1"))
    s.votes_of_post("x:1")
    assert [kwargs for _, kwargs in s.db.calls] == [{}, {}, {}]


def test_the_deployment_builds_the_store_with_the_settings_limit(monkeypatch):
    import backend.adapters.firestore_store as module
    from backend.main import default_store

    made = {}

    class Recording(FirestoreStore):
        def __init__(self, **kwargs):
            made.update(kwargs)

    monkeypatch.setattr(module, "FirestoreStore", Recording)
    default_store(Settings(store="firestore", google_cloud_project="demo"))
    assert made == {"project": "demo", "database": "(default)", "timeout_s": 5.0}
