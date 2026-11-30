"""A verdict settles the reputations once and only once (I7, 4.2.2, C.6, B.10): inside the
transaction that writes the verdict, for a verdict found by a recheck and for one found by a first
check; and the two details of the history entry that live in the same scoring step (table 4.7,
4.1.4, 4.1.8)."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from backend.adapters.memory_store import MemoryStore, _MemoryTransaction
from backend.adapters.store import AuthorRecord, StoreUnavailable, Tombstone, UserRecord
from backend.pipeline.audit import audit_fields, entry_hash
from backend.service.settlement import Settlement, cast_stamp, published_at
from backend.times import iso, stamp

from . import test_chain
from .conftest import agree, auth, schema_errors
from .invariants import SETTLED_BY_HAND, check_invariants
from .test_robustness import (
    BUSES,
    FOUND_FALSE,
    SCHED,
    STEADY,
    Clock,
    FakeFactChecks,
    ManyUsers,
    make,
)

AUTHOR = "sample_city_news"  # FakeReader's author
# FOUND_FALSE was published on 2026-10-14, which begins in Malaysia at 16:00 UTC the day before.
PUBLISHED = datetime(2026, 10, 13, 16, 0, tzinfo=UTC)


# ------------------------------------------------------------------ helpers


def vote(client, post_id, choice, n):
    response = client.post(
        f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(f"tok-user-{n}")
    )
    assert response.status_code == 200, response.text
    return response.json()


def recheck(client):
    response = client.post("/internal/recheck", headers=SCHED)
    assert response.status_code == 200, response.text
    return response.json()


def remove_account(store, uid):
    """The account's record is gone (no tombstone): what a voter whose account no longer exists
    leaves behind."""
    if isinstance(store, MemoryStore):
        store.users.pop(uid)
    else:
        store._col("users").document(uid).delete()


def counts(store, uids):
    """Each account's (r, s), or what stands in the record's place."""
    found = {}
    for uid in uids:
        user = store.get_user(uid)
        found[uid] = (user.r, user.s) if isinstance(user, UserRecord) else user
    return found


def results(store, post_id):
    """Each vote's result, by its account."""
    return {v.uid: v.settled for v in store.votes_of_post(post_id)}


def author_counts(store):
    a = store.get_author(AUTHOR)
    return None if a is None else (a.true_count, a.false_count, a.r, a.s)


def three_votes(found=FOUND_FALSE, store=None):
    """A post whose first lookup failed, so it is due the next day, with three votes: user1
    (real) and user3 (fake) the day before the fact-check's publication day, user2 (fake) at the
    first moment of that day (Malaysian). The recheck then finds `found`."""
    clock = Clock()  # 2026-10-12 04:00 UTC
    facts = FakeFactChecks("error")
    client, _ = make(store=store, verifier=ManyUsers(), fact_checks=facts, clock=clock)
    agree(client, ["tok-user-1", "tok-user-2", "tok-user-3"])
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    vote(client, post_id, "real", 1)
    vote(client, post_id, "fake", 3)
    clock.now = PUBLISHED
    vote(client, post_id, "fake", 2)
    facts.mode, facts.found = "ok", found
    return client, post_id, clock


# ------------------------------------------------------------------ the publication day


def test_the_publication_day_begins_at_malaysian_midnight_and_compares_with_any_cast_time():
    assert published_at("2026-10-14") == "2026-10-13T16:00:00.000000Z"
    # The first moment of the day is not before it; a microsecond earlier is.
    assert cast_stamp(iso(PUBLISHED)) == published_at("2026-10-14")
    assert cast_stamp("2026-10-13T15:59:59.999999Z") < published_at("2026-10-14")
    # iso() leaves out a zero fraction; as written, "16:00:00.5Z" would sort before "16:00:00Z".
    assert cast_stamp("2026-10-13T16:00:00.5Z") > published_at("2026-10-14")
    assert stamp(PUBLISHED) == published_at("2026-10-14")


# ------------------------------------------------------------------ a recheck's verdict


def test_a_recheck_settles_the_votes_before_the_publication_day_and_the_author_once():
    client, post_id, _ = three_votes()
    store = client.app.state.service.store
    remove_account(store, "user3")
    assert recheck(client)["processed"] == 1
    # user1 voted real on a false claim: wrong; user3 voted fake: right, though no account is
    # left to count it; user2 voted on the publication day and is not counted.
    assert results(store, post_id) == {"user1": "wrong", "user3": "right", "user2": None}
    assert counts(store, ["user1", "user2", "user3"]) == {
        "user1": (0, 1),
        "user2": (0, 0),
        "user3": None,
    }
    assert author_counts(store) == (0, 1, 0, 1)
    record = store.get_post(post_id)
    assert record.settled_fact_check == FOUND_FALSE.claim_hash
    assert record.score["basis"] == "fact_check" and record.fact_check["next_recheck_at"] is None
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_published_verdict_is_what_every_reader_is_told_signed_in_or_not():
    """B.9: a post whose verdict is published takes no more votes, whoever reads it. The reason
    is verdict_published before signed_out, so a reader who is not signed in is not asked to
    sign in to vote; the numbers show to everyone, and a vote is 409 voting_closed."""
    client, post_id, _ = three_votes()
    agree(client, ["tok-user-4"])
    assert recheck(client)["processed"] == 1
    for headers in ({}, auth("tok-user-4"), auth("tok-user-1")):
        read = client.get(f"/posts/{post_id}", headers=headers)
        assert schema_errors("Result", read.json()) == []
        crowd = read.json()["crowd"]
        assert (crowd["can_vote"], crowd["cannot_vote_reason"]) == (False, "verdict_published")
        assert crowd["voting_reopens_on"] is None
        assert (crowd["real_votes"], crowd["fake_votes"]) == (1, 2)
    store = client.app.state.service.store
    entries, votes = store.entries_of(post_id), store.votes_of_post(post_id)
    score = client.get(f"/posts/{post_id}").json()["score"]
    assert (score["trust_index"], score["basis"]) == (10, "fact_check")
    refused = client.post(
        f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-user-4")
    )
    assert refused.status_code == 409 and refused.json()["code"] == "voting_closed"
    assert schema_errors("Error", refused.json()) == []
    # UC-07: the refused vote leaves the post as the verdict left it.
    assert store.entries_of(post_id) == entries and store.votes_of_post(post_id) == votes
    assert store.get_vote(post_id, "user4") is None
    assert client.get(f"/posts/{post_id}").json()["score"] == score


def test_the_same_verdict_passed_through_the_recheck_again_moves_no_count():
    client, post_id, clock = three_votes()
    service = client.app.state.service
    store = service.store
    due = store.posts_due_for_recheck("2026-10-14", 200)
    assert recheck(client)["processed"] == 1
    settled = (results(store, post_id), counts(store, ["user1", "user2", "user3"]))
    author, entries = author_counts(store), store.entries_of(post_id)

    # The recheck's transaction once more, on the stored post, with the same verdict.
    found = replace(FOUND_FALSE, last_searched_at=iso(clock()))
    step = Settlement(service.pipeline.crowd)
    store.transaction(lambda tx: service.jobs._recheck_post(tx, post_id, found, step))
    # A second run that still holds the post in its list of due posts.
    store.posts_due_for_recheck = lambda day, limit: due
    assert recheck(client)["processed"] == 1
    # The ordinary next run: the post is no longer due.
    del store.posts_due_for_recheck
    assert recheck(client)["processed"] == 0

    assert (results(store, post_id), counts(store, ["user1", "user2", "user3"])) == settled
    assert author_counts(store) == author and store.entries_of(post_id) == entries
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_vote_that_holds_a_result_is_never_settled_again():
    """I7, C.6: each vote's result is kept on the vote. A vote that already holds one is passed
    over by a settlement: its result stays and its account's count does not move a second time."""
    client, post_id, _ = three_votes()
    store = client.app.state.service.store
    store.put_vote(replace(store.get_vote(post_id, "user1"), settled="right"))
    assert recheck(client)["processed"] == 1
    # user1 voted real on a false claim, which a first settlement would call wrong.
    assert results(store, post_id) == {"user1": "right", "user3": "right", "user2": None}
    assert counts(store, ["user1", "user3"]) == {"user1": (0, 0), "user3": (1, 0)}


@pytest.mark.parametrize("second_lookup", ["nothing", "error"])
def test_a_post_that_holds_a_verdict_is_left_as_it_is_by_a_later_recheck(second_lookup):
    """UC-09, I7: only posts without a verdict are searched again. A run whose list of due posts
    is stale passes a settled post through the recheck's transaction; whatever its lookup says,
    the verdict, the history and every count stay as they were."""
    client, post_id, _ = three_votes()
    service = client.app.state.service
    store, facts = service.store, service.pipeline.fact_checks
    due = store.posts_due_for_recheck("2026-10-14", 200)
    assert recheck(client)["processed"] == 1
    post, entries = store.get_post(post_id), store.entries_of(post_id)
    settled = (results(store, post_id), counts(store, ["user1", "user2", "user3"]))
    author = author_counts(store)
    assert post.score["basis"] == "fact_check" and post.fact_check["next_recheck_at"] is None

    store.posts_due_for_recheck = lambda day, limit: due
    facts.mode, facts.found = ("ok", None) if second_lookup == "nothing" else ("error", None)
    recheck(client)
    assert store.get_post(post_id) == post and store.entries_of(post_id) == entries
    assert (results(store, post_id), counts(store, ["user1", "user2", "user3"])) == settled
    assert author_counts(store) == author
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


class CommitFails(MemoryStore):
    """While armed, the next transaction that writes a history entry fails at its commit, so none
    of its writes lands."""

    armed = False

    def transaction(self, fn):
        with self._lock:
            transaction = _MemoryTransaction(self)
            result = fn(transaction)
            if self.armed and transaction._created:
                self.armed = False
                raise StoreUnavailable("the commit did not answer")
            transaction.commit()
            return result


def test_a_verdict_whose_commit_fails_writes_nothing_and_the_next_run_settles_once():
    store = CommitFails()
    client, post_id, _ = three_votes(store=store)
    before = (store.get_post(post_id), results(store, post_id), author_counts(store))
    store.armed = True
    assert client.post("/internal/recheck", headers=SCHED).status_code == 503
    assert (store.get_post(post_id), results(store, post_id), author_counts(store)) == before
    assert [e.cause for e in store.entries_of(post_id)] == ["first_check"]
    assert recheck(client)["processed"] == 1
    assert [e.cause for e in store.entries_of(post_id)] == ["first_check", "fact_check"]
    assert results(store, post_id) == {"user1": "wrong", "user3": "right", "user2": None}
    assert counts(store, ["user1", "user3"]) == {"user1": (0, 1), "user3": (1, 0)}
    assert author_counts(store) == (0, 1, 0, 1)
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_verdict_without_a_review_date_settles_the_author_only():
    client, post_id, _ = three_votes(replace(FOUND_FALSE, review_date=None))
    store = client.app.state.service.store
    assert recheck(client)["processed"] == 1
    assert results(store, post_id) == {"user1": None, "user3": None, "user2": None}
    assert set(counts(store, ["user1", "user2", "user3"]).values()) == {(0, 0)}
    assert author_counts(store) == (0, 1, 0, 1)
    assert store.get_post(post_id).settled_fact_check == FOUND_FALSE.claim_hash
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_mixed_rating_settles_nobody_and_marks_the_post():
    mixed = replace(FOUND_FALSE, rating_text="Mixture", mapped_score=50)
    client, post_id, _ = three_votes(mixed)
    store = client.app.state.service.store
    assert recheck(client)["processed"] == 1
    record = store.get_post(post_id)
    assert record.score["trust_index"] == 50 and record.score["basis"] == "fact_check"
    assert set(results(store, post_id).values()) == {None}
    assert set(counts(store, ["user1", "user2", "user3"]).values()) == {(0, 0)}
    assert author_counts(store) is None
    assert record.settled_fact_check == mixed.claim_hash
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_removed_author_is_not_updated_and_a_tombstone_keeps_its_place():
    client, post_id, _ = three_votes()
    store = client.app.state.service.store
    store.put_author(AuthorRecord(AUTHOR, removed=True))
    # user1's account was deleted after the vote; its vote is still there (4.1.7).
    tombstone = Tombstone("user1", "2026-10-13T00:00:00Z", "2026-10-14T00:00:00.000000Z")
    store.put_tombstone(tombstone)
    assert recheck(client)["processed"] == 1
    assert store.get_author(AUTHOR) == AuthorRecord(AUTHOR, removed=True)
    assert store.get_user("user1") == tombstone
    assert results(store, post_id)["user1"] == "wrong"
    assert counts(store, ["user3"]) == {"user3": (1, 0)}
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


def test_a_lookup_that_breaks_the_record_is_not_searched_at_a_recheck():
    client, post_id, _ = three_votes(replace(FOUND_FALSE, mapped_score=60))
    store = client.app.state.service.store
    summary = recheck(client)
    assert (summary["processed"], summary["failed"]) == (0, 1)
    record = store.get_post(post_id)
    assert record.fact_check["searched"] is False and record.score["basis"] == "blended"
    assert record.settled_fact_check is None and author_counts(store) is None


# ------------------------------------------------------------------ a first check's verdict


def test_a_first_check_that_finds_a_verdict_settles_the_author_once():
    client, _ = make(fact_checks=FakeFactChecks(found=FOUND_FALSE))
    store = client.app.state.service.store
    first = client.post("/checks", json={"url": BUSES}).json()
    post_id = first["post_id"]
    assert first["result"]["score"]["trust_index"] == 10
    assert author_counts(store) == (0, 1, 0, 1)
    assert store.get_post(post_id).settled_fact_check == FOUND_FALSE.claim_hash
    again = client.post("/checks", json={"url": BUSES}).json()
    assert again["from_cache"] is True and again["result"] == first["result"]
    assert author_counts(store) == (0, 1, 0, 1)
    assert check_invariants(store, check_lease_s=STEADY.check_lease_s) == []


@pytest.mark.parametrize(
    "broken",
    [replace(FOUND_FALSE, mapped_score=60), replace(FOUND_FALSE, claim_hash=None)],
    ids=["score_outside_the_table", "no_claim_hash"],
)
def test_a_first_check_whose_lookup_breaks_the_record_is_not_searched(broken):
    client, _ = make(fact_checks=FakeFactChecks(found=broken))
    result = client.post("/checks", json={"url": BUSES}).json()["result"]
    assert schema_errors("Result", result) == []
    fc = result["fact_check"]
    assert (fc["searched"], fc["last_searched_at"], fc["found"]) == (False, None, False)
    assert result["score"]["basis"] == "blended"
    assert author_counts(client.app.state.service.store) is None


def test_every_answer_validates_and_none_carries_the_claims_hash():
    """The store keeps fact_check.claim_hash (figure 4.3); the contract's FactCheck has no such
    field, so no answer carries it."""
    client, post_id, _ = three_votes()
    first = client.post("/checks", json={"url": BUSES}).json()
    assert recheck(client)["processed"] == 1
    store = client.app.state.service.store
    assert store.get_post(post_id).fact_check["claim_hash"] == FOUND_FALSE.claim_hash
    viewer = auth("tok-user-1")
    answers = {
        "Result": [
            client.get(f"/posts/{post_id}").json(),
            client.get(f"/posts/{post_id}", headers=viewer).json(),
            client.post("/checks", json={"url": BUSES}).json()["result"],
            first["result"],
        ],
        "History": [client.get(f"/posts/{post_id}/history").json()],
        "VoteList": [client.get("/me/votes", headers=viewer).json()],
    }
    for schema, bodies in answers.items():
        for body in bodies:
            assert schema_errors(schema, body) == [], schema
            assert "claim_hash" not in repr(body), schema
    assert answers["Result"][0]["fact_check"]["applies"] is True


# ------------------------------------------------------------------ the history entry (table 4.7)


def test_votes_that_leave_the_index_refresh_the_open_entry_and_its_hash_recomputes():
    """Table 4.7: a votes entry's `at` is the day's last vote and its totals the totals then, also
    when that vote left the rounded index where it was."""
    clock = test_chain.Clock()
    client = test_chain.make(clock=clock)
    post_id = test_chain.checked(client, "Buses are free on Sundays.")
    vote_url = f"/posts/{post_id}/vote"
    client.post(vote_url, json={"vote": "real"}, headers=auth("tok-alice"))
    _, [_, opened] = test_chain.history(client, post_id)
    clock.advance(minutes=5)
    client.post(vote_url, json={"vote": "real"}, headers=auth("tok-bob"))
    body, [_, entry] = test_chain.history(client, post_id)
    # The second vote left the index at 51; the entry still takes its time and totals.
    assert (opened["after"], entry["after"]) == (51, 51)
    assert entry["at"] == iso(clock()) and entry["at"] != opened["at"]
    stored = client.app.state.service.store.get_entry(post_id, entry["seq"])
    assert (stored.real_votes, stored.fake_votes, stored.entry_hash) == (2, 0, None)
    clock.advance(days=1)
    test_chain.run(client, "daily")
    body, [_, closed] = test_chain.history(client, post_id)
    assert closed["at"] == entry["at"] and closed["entry_hash"] is not None
    fields = audit_fields({**closed, "real_votes": 2, "fake_votes": 0}, body["post_key"])
    assert entry_hash(fields) == closed["entry_hash"]


@pytest.mark.parametrize("lookup", ["nothing", "error"])
def test_a_recheck_without_a_verdict_leaves_the_days_votes_entry_open(lookup):
    """4.1.4, 4.1.8, table 4.7: only a verdict that applies closes the day's open votes entry
    early. After a recheck that finds nothing, or whose lookup fails, the entry is still open, and
    a later vote of the same day lands on it: one votes entry for the day, with both votes."""
    facts = FakeFactChecks("error")  # the first lookup fails: the post is due the next day
    clock = test_chain.Clock()
    client = test_chain.make(clock=clock, facts=facts)
    store = client.app.state.service.store
    post_id = test_chain.checked(client, "Buses are free on Sundays.")
    vote_url = f"/posts/{post_id}/vote"
    clock.advance(days=1)
    client.post(vote_url, json={"vote": "real"}, headers=auth("tok-alice"))
    facts.mode, facts.found = ("ok", None) if lookup == "nothing" else ("error", None)
    summary = client.post("/internal/recheck", headers=SCHED).json()
    assert (summary["processed"], summary["failed"]) == ((1, 0) if lookup == "nothing" else (0, 1))
    [_, votes] = store.entries_of(post_id)
    assert (votes.cause, votes.entry_hash, votes.real_votes) == ("votes", None, 1)

    clock.advance(minutes=5)
    client.post(vote_url, json={"vote": "real"}, headers=auth("tok-bob"))
    [_, votes] = store.entries_of(post_id)
    assert (votes.cause, votes.entry_hash, votes.real_votes) == ("votes", None, 2)
    assert votes.at == iso(clock())
    assert store.get_post(post_id).real_votes == 2
    assert check_invariants(store, SETTLED_BY_HAND) == []


def test_a_verdict_equal_to_the_index_closes_the_open_entry_in_its_transaction():
    """4.1.4, 4.1.8: a verdict closes the day's open votes entry in its own transaction, also
    when it leaves the index where it was; it adds no entry of its own."""
    facts = FakeFactChecks("error")
    clock = test_chain.Clock()
    client = test_chain.make(clock=clock, facts=facts)
    post_id = test_chain.checked(client, "Buses are free on Sundays.")
    vote_url = f"/posts/{post_id}/vote"
    client.post(vote_url, json={"vote": "real"}, headers=auth("tok-alice"))
    client.post(vote_url, json={"vote": "fake"}, headers=auth("tok-bob"))
    _, [_, open_entry] = test_chain.history(client, post_id)
    assert (open_entry["after"], open_entry["entry_hash"]) == (50, None)
    mixed = replace(FOUND_FALSE, rating_text="Mixture", mapped_score=50, review_date=None)
    facts.mode, facts.found = "ok", mixed
    clock.advance(days=1)
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    body, entries = test_chain.history(client, post_id)
    assert [e["cause"] for e in entries] == ["first_check", "votes"]
    closed = entries[1]
    assert closed["entry_hash"] is not None, "closed by the verdict, before the daily task"
    fields = audit_fields({**closed, "real_votes": 1, "fake_votes": 1}, body["post_key"])
    assert entry_hash(fields) == closed["entry_hash"]
    # It waits for the chain from the verdict's moment, a day after its last vote (table 4.10),
    # and the route returns nothing of that.
    stored = client.app.state.service.store.get_entry(post_id, 2)
    assert stored.closed_at == iso(clock.now) and stored.at < stored.closed_at
    assert "closed_at" not in closed
    record = client.app.state.service.store.get_post(post_id)
    assert record.score["basis"] == "fact_check" and record.voting_open is False
    assert check_invariants(client.app.state.service.store, SETTLED_BY_HAND) == []


def test_the_settlement_reads_nothing_more_without_a_verdict():
    """`read` is None without a verdict that applies, and for one the post settled already."""
    client, post_id, _ = three_votes()
    service = client.app.state.service
    step = Settlement(service.pipeline.crowd)
    record = service.store.get_post(post_id)
    assert service.store.transaction(lambda tx: step.read(tx, record)) is None
    assert recheck(client)["processed"] == 1
    record = service.store.get_post(post_id)
    assert service.store.transaction(lambda tx: step.read(tx, record)) is None
