"""4.3.4, the ninth difficulty: the early close of a day's votes entry by a verdict, in the two
variants the design adds to the timeline of 4.2.6.

The verdict lands at 00:05 of the next Malaysian day: its entry is of that day, the day before's
votes entry is closed by it, and the daily run at 00:10 leaves that entry's hash as it was, its
root equal to a full rebuild of the day's leaves (RFC 6962).

A vote lands between two attempts of the verdict's transaction: Firestore aborts a transaction
whose reads another commit changed and runs it again (4.2.2), and `VoteBetweenAttempts` does the
same in memory, letting the vote commit after the verdict's first attempt and before its second.
The vote is then in the entry the verdict closes, and settled with it; a vote after the commit is
refused as closed. Either way no vote is lost and none is counted after the close.
"""

from dataclasses import replace
from datetime import UTC, datetime

from backend.adapters.memory_store import MemoryStore, _MemoryTransaction
from backend.pipeline.audit import leaf_hash, merkle_root

from . import test_chain
from .conftest import USERS, auth
from .invariants import SETTLED_BY_HAND, check_invariants
from .test_robustness import FOUND_FALSE, SCHED, FakeFactChecks

DAY_D, DAY_NEXT = "2026-11-07", "2026-11-08"
# 00:05 and 00:10 in Kuala Lumpur on the day after DAY_D.
FIVE_PAST_MIDNIGHT = datetime(2026, 11, 7, 16, 5, tzinfo=UTC)
TEN_PAST_MIDNIGHT = datetime(2026, 11, 7, 16, 10, tzinfo=UTC)
# Published after the test's days, so the votes are settled (C.6).
VERDICT = replace(FOUND_FALSE, review_date="2026-11-20")


def a_post_and_a_vote(store=None, days_later=0):
    """A post read from X at 18:00 on DAY_D whose lookup failed, so it is due the next day, and
    Alice's vote on it `days_later` days after: that day's votes entry is open. The next lookup
    finds VERDICT. Returns the client, the post and the clock."""
    facts, clock = FakeFactChecks("error"), test_chain.Clock()
    client = test_chain.make(clock=clock, store=store, facts=facts)
    post_id = test_chain.checked(client)
    clock.advance(days=days_later)
    url = f"/posts/{post_id}/vote"
    assert client.post(url, json={"vote": "real"}, headers=auth("tok-alice")).status_code == 200
    facts.mode, facts.found = "ok", VERDICT
    return client, post_id, clock


def test_a_verdict_at_five_past_midnight_closes_the_day_befores_votes_entry():
    client, post_id, clock = a_post_and_a_vote()
    store = client.app.state.service.store
    [_, votes] = store.entries_of(post_id)
    assert (votes.day, votes.entry_hash) == (DAY_D, None)

    clock.now = FIVE_PAST_MIDNIGHT
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    first, closed, verdict = store.entries_of(post_id)
    assert (verdict.cause, verdict.day) == ("fact_check", DAY_NEXT)
    assert (closed.day, closed.real_votes) == (DAY_D, 1) and closed.entry_hash is not None
    assert verdict.prev_hash == closed.entry_hash

    clock.now = TEN_PAST_MIDNIGHT
    assert test_chain.run(client, "daily", day=DAY_D)["merkle_root"] is not None
    assert store.get_entry(post_id, closed.seq) == closed, "the daily run changed a closed entry"
    audit = client.get(f"/audit/{DAY_D}").json()
    day_d = sorted((first, closed), key=lambda e: (e.post_key, e.seq))
    assert [leaf["entry_hash"] for leaf in audit["leaves"]] == [e.entry_hash for e in day_d]
    assert audit["entry_count"] == len(day_d)
    rebuilt = merkle_root([leaf_hash(e.entry_hash) for e in day_d])
    assert audit["merkle_root"] == rebuilt.hex()
    assert check_invariants(store, SETTLED_BY_HAND) == []


class VoteBetweenAttempts(MemoryStore):
    """The first time a transaction writes a verdict's history entry, its attempt is given up
    before the commit, `between` runs (a vote, in a transaction of its own, which commits), and
    the transaction is asked for again, as Firestore does after ABORTED. Nothing of the first
    attempt is written."""

    between = None

    def transaction(self, fn):
        with self._lock:
            attempt = _MemoryTransaction(self)
            causes = []
            result = fn(NotingCauses(attempt, causes))
            if self.between is not None and "fact_check" in causes:
                between, self.between = self.between, None
                between()
                return self.transaction(fn)
            attempt.commit()
            return result


class NotingCauses:
    """A transaction that notes the cause of each history entry it appends."""

    def __init__(self, tx, causes: list):
        self.tx = tx
        self.causes = causes

    def append_history(self, entry):
        self.causes.append(entry.cause)
        self.tx.append_history(entry)

    def __getattr__(self, name):
        return getattr(self.tx, name)


def test_a_vote_between_two_attempts_of_the_verdict_is_in_the_entry_it_closes():
    store = VoteBetweenAttempts()
    client, post_id, clock = a_post_and_a_vote(store, days_later=1)
    service = client.app.state.service
    answers = []
    # Same thread as the verdict's transaction, so the vote goes through the service (the
    # store's lock is the thread's own).
    store.between = lambda: answers.append(service.vote(post_id, "real", USERS["tok-bob"]))
    clock.advance(hours=1)  # 19:00 on DAY_NEXT, the day the post is due and Alice voted

    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    assert store.between is None and len(answers) == 1, "the vote did not land in between"
    _, closed, verdict = store.entries_of(post_id)
    assert (closed.cause, closed.day, closed.real_votes) == ("votes", DAY_NEXT, 2)
    assert closed.entry_hash is not None
    assert verdict.prev_hash == closed.entry_hash
    # Settled with the verdict: both votes were cast before its publication day.
    assert {v.uid: v.settled for v in store.votes_of_post(post_id)} == {
        "alice": "wrong",
        "bob": "wrong",
    }
    # After the commit, a vote is refused as closed and changes nothing.
    entries = store.entries_of(post_id)
    late = client.post(
        f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-participant")
    )
    assert late.status_code == 409 and late.json()["code"] == "voting_closed"
    assert store.entries_of(post_id) == entries and len(store.votes_of_post(post_id)) == 2
    assert check_invariants(store, SETTLED_BY_HAND) == []
