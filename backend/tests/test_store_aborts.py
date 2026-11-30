"""System design 4.3.4 and table 4.9: a transaction that Firestore aborts (ABORTED) is run again,
five attempts at most, and every failure of the store becomes StoreUnavailable, which the API
answers with 503 and retry_after; it never degrades.

Without Firestore: a stand-in client whose transactions abort their first k commits drives the
client library's own `transactional` wrapper inside FirestoreStore.transaction, and the pauses
between the attempts are counted, not waited."""

import copy

import pytest
from google.api_core import exceptions as gexc

import backend.adapters.firestore_store as module
from backend.adapters.firestore_store import BACKOFF_S, MAX_ATTEMPTS, FirestoreStore, _aborted
from backend.adapters.memory_store import MemoryStore, _MemoryTransaction
from backend.adapters.store import EntryExists, StoreUnavailable

from .conftest import auth, count_documents
from .test_robustness import BUSES, STEADY, make

# ---- a stand-in for the client library's transaction


class Commits:
    """The commits of every transaction one client begins, in order: the first `aborted` of them
    fail with ABORTED, as when another transaction changed what this one read."""

    def __init__(self, aborted: int):
        self.aborted = aborted
        self.made = 0
        self.rolled_back = 0

    def commit(self):
        self.made += 1
        if self.made <= self.aborted:
            raise gexc.Aborted("another transaction changed what this one read")


class Transaction:
    """What the library's `transactional` wrapper uses of a transaction: begin, commit and
    rollback, its id, its number of attempts and whether it only reads."""

    _read_only = False

    def __init__(self, commits: Commits, max_attempts: int):
        self.commits = commits
        self._max_attempts = max_attempts
        self._id = None

    def _clean_up(self):
        self._id = None

    def _begin(self, retry_id=None):
        self._id = b"transaction"

    def _commit(self):
        self.commits.commit()

    def _rollback(self):
        self.commits.rolled_back += 1


class Client:
    """A client that only begins transactions; it keeps each one it began."""

    def __init__(self, commits: Commits):
        self.commits = commits
        self.begun: list[Transaction] = []

    def transaction(self, max_attempts):
        begun = Transaction(self.commits, max_attempts)
        self.begun.append(begun)
        return begun


class Pauses:
    """Stands in for the `time` module of the store: each pause is kept, none is waited."""

    def __init__(self):
        self.taken: list[float] = []

    def sleep(self, seconds: float):
        self.taken.append(seconds)


@pytest.fixture
def pauses(monkeypatch):
    taken = Pauses()
    monkeypatch.setattr(module, "time", taken)
    return taken


def store_aborting(aborted: int) -> FirestoreStore:
    """A FirestoreStore whose first `aborted` commits fail with ABORTED."""
    return FirestoreStore(client=Client(Commits(aborted)))


class Runs:
    """The function a transaction runs: it counts its runs and answers what it was given."""

    def __init__(self, answer):
        self.answer = answer
        self.count = 0

    def __call__(self, access):
        self.count += 1
        return self.answer


def test_five_attempts_at_most():
    """Table 4.9 and 4.2.2: at most five attempts of one transaction."""
    assert MAX_ATTEMPTS == 5


@pytest.mark.parametrize("aborted", range(MAX_ATTEMPTS))
def test_a_transaction_aborted_k_times_succeeds_on_the_next_attempt(aborted, pauses):
    """k aborted commits, k from 0 to one less than the attempts: the function runs k + 1 times,
    its answer is the transaction's, and a pause of the backoff comes before each new attempt."""
    s = store_aborting(aborted)
    runs = Runs("the answer")
    assert s.transaction(runs) == "the answer"
    assert runs.count == aborted + 1
    assert s.db.commits.made == aborted + 1
    assert s.db.commits.rolled_back == aborted
    assert len(pauses.taken) == aborted
    for attempt, seconds in enumerate(pauses.taken):
        base = BACKOFF_S[attempt]
        assert 0.5 * base <= seconds <= 1.5 * base


def test_each_attempt_is_a_transaction_of_one_attempt(pauses):
    """The store counts the attempts itself: the library is given one attempt each time, so it
    never runs the function again on its own and without a pause."""
    s = store_aborting(2)
    s.transaction(Runs(None))
    assert [begun._max_attempts for begun in s.db.begun] == [1, 1, 1]


def test_a_transaction_aborted_on_every_attempt_is_unavailable_after_five(pauses):
    """Every commit aborted: StoreUnavailable after exactly MAX_ATTEMPTS runs, with a pause between
    each two of them and none after the last; the error keeps ABORTED as its cause."""
    s = store_aborting(aborted=100)
    runs = Runs(None)
    with pytest.raises(StoreUnavailable) as raised:
        s.transaction(runs)
    assert runs.count == MAX_ATTEMPTS
    assert s.db.commits.made == MAX_ATTEMPTS
    assert len(pauses.taken) == MAX_ATTEMPTS - 1
    assert f"aborted {MAX_ATTEMPTS} times" in str(raised.value)
    assert _aborted(raised.value)


@pytest.mark.parametrize(
    "error",
    [
        gexc.ServiceUnavailable("unavailable"),
        gexc.DeadlineExceeded("deadline exceeded"),
        gexc.ResourceExhausted("resource exhausted"),
        gexc.InternalServerError("internal"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_a_transaction_that_fails_otherwise_is_not_run_again(error, pauses):
    """Table 4.9: a store that is unavailable, out of quota or out of time is StoreUnavailable at
    once; only ABORTED is a reason to run the function again."""
    s = store_aborting(0)

    def fails(access):
        raise error

    with pytest.raises(StoreUnavailable) as raised:
        s.transaction(fails)
    assert raised.value.__cause__ is error
    assert len(s.db.begun) == 1 and pauses.taken == []


def test_an_error_of_the_function_passes_through_and_is_not_run_again(pauses):
    """An error that is not the store's (a refusal of the service, say) is the caller's: it is
    raised as it is, the transaction is rolled back and nothing runs again."""
    s = store_aborting(0)

    def refuses(access):
        raise KeyError("not the store's")

    with pytest.raises(KeyError):
        s.transaction(refuses)
    assert len(s.db.begun) == 1 and s.db.commits.made == 0 and s.db.commits.rolled_back == 1
    assert pauses.taken == []


# ---- the guard: which errors of the client library become StoreUnavailable


def raising(error):
    """A call that raises `error`, for the guard to run."""

    def call():
        raise error

    return call


def caused_by(error: BaseException, cause: BaseException) -> BaseException:
    """`error` raised from `cause`, as `raise error from cause` leaves it."""
    error.__cause__ = cause
    return error


@pytest.mark.parametrize(
    "error",
    [
        gexc.Aborted("aborted"),
        gexc.DeadlineExceeded("deadline exceeded"),
        gexc.ServiceUnavailable("unavailable"),
        gexc.ResourceExhausted("resource exhausted"),
        gexc.InternalServerError("internal"),
        gexc.RetryError("the retry ran out of time", gexc.ServiceUnavailable("unavailable")),
        # The client library reports a commit aborted on its last attempt this way.
        caused_by(ValueError("failed to commit"), gexc.Aborted("aborted")),
    ],
    ids=lambda e: type(e).__name__,
)
def test_each_failure_of_the_store_becomes_store_unavailable(error):
    with pytest.raises(StoreUnavailable) as raised:
        FirestoreStore(client=Client(Commits(0)))._guard(raising(error))
    assert raised.value.__cause__ is error


def test_a_key_that_is_taken_is_entry_exists():
    """4.1.4: a history entry is created only once; the store says so with its own error."""
    with pytest.raises(EntryExists):
        FirestoreStore(client=Client(Commits(0)))._guard(raising(gexc.AlreadyExists("taken")))


@pytest.mark.parametrize(
    "error",
    [
        ValueError("a plain value error"),
        caused_by(ValueError("from something else"), KeyError("not the store's")),
        KeyError("not the store's"),
        gexc.NotFound("not found"),
        gexc.PermissionDenied("denied"),
    ],
    ids=lambda e: f"{type(e).__name__}-{type(e.__cause__).__name__}",
)
def test_an_error_the_guard_does_not_know_passes_through_unchanged(error):
    with pytest.raises(type(error)) as raised:
        FirestoreStore(client=Client(Commits(0)))._guard(raising(error))
    assert raised.value is error


# ---- through the API: a vote whose transaction fails


class CommitFails(MemoryStore):
    """A memory store whose transactions, while `failing` is set, run their function to the end
    and then fail to commit, as a Firestore transaction aborted on every attempt does: the
    function's writes are kept back and never applied."""

    failing = False
    runs = 0

    def transaction(self, fn):
        if not self.failing:
            return super().transaction(fn)
        with self._lock:
            self.runs += 1
            fn(_MemoryTransaction(self))
            raise StoreUnavailable(f"the transaction was aborted {MAX_ATTEMPTS} times")


def documents(store: MemoryStore) -> dict:
    """What a vote may write: the votes, the posts and the history."""
    return {name: copy.deepcopy(getattr(store, name)) for name in ("votes", "posts", "history")}


def test_a_vote_whose_transaction_fails_is_503_and_changes_nothing():
    """4.2.2 and table 4.9: a vote whose transaction cannot commit answers 503 with retry_after
    and its Retry-After header; neither the vote nor the post nor the history changed, and the
    same vote sent again counts."""
    store = CommitFails()
    client, _ = make(store=store)
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    before = documents(store)
    store.failing = True
    url = f"/posts/{post_id}/vote"
    failed = client.post(url, json={"vote": "real"}, headers=auth("tok-alice"))
    assert store.runs == 1, "the vote's transaction did not run"
    assert failed.status_code == 503
    assert failed.json()["code"] == "service_unavailable"
    assert failed.json()["retry_after"] == STEADY.store_retry_after_s == 1
    assert failed.headers["Retry-After"] == "1"
    assert documents(store) == before
    assert store.get_vote(post_id, "alice") is None
    assert count_documents(store, "votes") == 0
    store.failing = False
    again = client.post(url, json={"vote": "real"}, headers=auth("tok-alice"))
    assert again.status_code == 200 and again.json()["crowd"]["real_votes"] == 1
