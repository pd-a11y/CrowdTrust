"""4.3.4, the fifth difficulty: a check and a job ended part-way, then run again.

A check is ended at the three moments the design names: while it reads the post through oEmbed,
while it is scored, and as it writes the result back. The end is an exception of the test's own,
`Killed`, a BaseException that nothing in the service catches: the nearest thing to a killed
process that a test in one process can do. From that moment the store the ended service used
answers nothing more (`KillableStore`), so no `finally` block of it writes either. A new service
over the same store, its clock past the check's lease, then checks the post again: the retry
completes, the registration is taken over (4.2.2), the post has one first-check entry, and the
seven invariants hold.

The recheck is ended the same way right after the commit of its k-th post, for each k of a run of
four: its lease is never released, a new service takes it over once it has run out (C.7), and the
rerun takes only the posts after the k-th; each history entry and each settlement exists once.

What this does not cover: the state a real kill loses with the process and a BaseException does
not, such as the instance's counters, its thread pool and the model's lock; and the design's own
form of the test, a subprocess ended by a signal at the same steps against the emulator.
"""

import pytest

from backend.pipeline.interfaces import CheckRequest

from .conftest import auth, make_store
from .invariants import check_invariants
from .test_robustness import (
    BUSES,
    FOUND_FALSE,
    SCHED,
    STEADY,
    Clock,
    FakeFactChecks,
    FakeMachine,
    FakeReader,
    make,
)

BUSES_ID = "x:1845000000000000000"
# Past STEADY's check lease (0.2 s) and task lease (0.5 s).
PAST_THE_LEASE_S = 1


class Killed(BaseException):
    """The process ends here. Not an Exception, so no `except Exception` of the service stops
    it."""


class KillableStore:
    """The store as one process sees it: every call goes to `inner` until the process is killed,
    and after that none does.

    `kill_at_transaction(n)` kills the process as the n-th transaction from now is about to run,
    so that it writes nothing. `kill_after_post(k)` kills it right after the commit of the k-th
    transaction from now that reads a post."""

    def __init__(self, inner):
        self.inner = inner
        self.dead = False
        self.transactions_left = None
        self.posts_left = None

    def kill_at_transaction(self, n: int) -> None:
        self.transactions_left = n

    def kill_after_post(self, k: int) -> None:
        self.posts_left = k

    def __getattr__(self, name):
        if self.dead:
            raise Killed(name)
        return getattr(self.inner, name)

    def transaction(self, fn):
        if self.dead:
            raise Killed("transaction")
        if self.transactions_left is not None:
            self.transactions_left -= 1
            if self.transactions_left == 0:
                self.dead = True
                raise Killed("before the transaction")
        read_a_post = []

        def watched(tx):
            return fn(Watching(tx, read_a_post))

        result = self.inner.transaction(watched)
        if self.posts_left is not None and read_a_post:
            self.posts_left -= 1
            if self.posts_left == 0:
                self.dead = True
                raise Killed("after the commit")
        return result


class Watching:
    """A transaction that notes whether a post was read in it."""

    def __init__(self, tx, read_a_post: list):
        self.tx = tx
        self.read_a_post = read_a_post

    def __getattr__(self, name):
        if name == "get_post":
            self.read_a_post.append(True)
        return getattr(self.tx, name)


class KilledReader(FakeReader):
    def read(self, url):
        raise Killed("reading oEmbed")


class KilledMachine(FakeMachine):
    def score(self, post, author):
        raise Killed("scoring")


# ------------------------------------------------------------------ a check, three moments


def ended_check(moment: str):
    """A check of BUSES ended at `moment`; returns the store it used and the clock."""
    clock, inner = Clock(), make_store()
    store = KillableStore(inner)
    fakes = {}
    if moment == "reading":
        fakes["reader"] = KilledReader()
    elif moment == "scoring":
        fakes["machine"] = KilledMachine()
    client, _ = make(STEADY, store=store, clock=clock, **fakes)
    if moment == "write-back":
        # The registration is the first transaction of the check, the close the second.
        store.kill_at_transaction(2)
    with pytest.raises(Killed):
        client.app.state.service.check(CheckRequest(url=BUSES), None)
    return inner, clock


@pytest.mark.parametrize("moment", ["reading", "scoring", "write-back"])
def test_a_check_ended_part_way_is_taken_over_after_its_lease(moment):
    store, clock = ended_check(moment)
    registered = store.get_post(BUSES_ID)
    ended_id = registered.running_check_id
    assert ended_id is not None and registered.gate is None
    assert store.get_check(ended_id).status == "running"
    assert store.entries_of(BUSES_ID) == []

    clock.advance(seconds=PAST_THE_LEASE_S)
    client, pipeline = make(STEADY, store=store, clock=clock)
    retry = client.post("/checks", json={"url": BUSES})

    assert retry.status_code == 200 and retry.json()["from_cache"] is False
    assert retry.json()["check_id"] != ended_id
    assert client.app.state.service.metrics.snapshot()["lease_taken_over:check"] == 1
    assert pipeline.machine.calls == 1
    assert [e.cause for e in store.entries_of(BUSES_ID)] == ["first_check"]
    assert store.get_post(BUSES_ID).running_check_id is None
    assert store.get_check(ended_id).status == "running"  # nobody writes that it ended
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


# ------------------------------------------------------------------ a recheck, after post k

POSTS = [f"https://x.com/sample_city_news/status/184500000000000000{n}" for n in range(4)]


def four_posts_with_a_vote(store, clock):
    """Four posts read from X whose first lookup failed, so all are due the next day, each with
    Alice's vote; the next day's lookup finds them false. Returns their ids."""
    client, _ = make(STEADY, store=store, clock=clock, fact_checks=FakeFactChecks("error"))
    post_ids = []
    for url in POSTS:
        post_id = client.post("/checks", json={"url": url}).json()["post_id"]
        vote = client.post(
            f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice")
        )
        assert vote.status_code == 200, vote.text
        post_ids.append(post_id)
    clock.advance(days=1)
    facts = client.app.state.service.pipeline.fact_checks
    facts.mode, facts.found = "ok", FOUND_FALSE
    return client, post_ids


@pytest.mark.parametrize("k", [1, 2, 3, 4])
def test_a_recheck_ended_after_its_kth_post_is_finished_by_the_rerun_once(k):
    clock, inner = Clock(), make_store()
    store = KillableStore(inner)
    client, post_ids = four_posts_with_a_vote(store, clock)
    store.kill_after_post(k)
    with pytest.raises(Killed):
        client.app.state.service.recheck()
    settled = [p for p in post_ids if inner.get_post(p).score["basis"] == "fact_check"]
    assert len(settled) == k

    clock.advance(seconds=PAST_THE_LEASE_S)
    facts = FakeFactChecks("ok", found=FOUND_FALSE)
    rerun, _ = make(STEADY, store=inner, clock=clock, fact_checks=facts)
    summary = rerun.post("/internal/recheck", headers=SCHED).json()

    assert (summary["processed"], summary["failed"], summary["due_left"]) == (4 - k, 0, 0)
    assert facts.calls == 4 - k, "a post the ended run had settled was searched again"
    assert rerun.app.state.service.metrics.snapshot()["lease_taken_over:job"] == 1
    for post_id in post_ids:
        # A new account's capped vote leaves the index where it was, so it adds no entry.
        causes = [e.cause for e in inner.entries_of(post_id)]
        assert causes == ["first_check", "fact_check"], post_id
        assert inner.get_vote(post_id, "alice").settled == "wrong"
    alice, author = inner.get_user("alice"), inner.get_author("sample_city_news")
    assert (alice.r, alice.s) == (0, 4)
    assert (author.true_count, author.false_count) == (0, 4)
    assert check_invariants(inner, check_lease_s=STEADY.check_lease_s) == []
