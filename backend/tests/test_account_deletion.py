"""DELETE /me in three steps (4.1.7, C.2): the tombstone over the account's record, the account's
votes released one transaction each (anonymous on a closed post, taken out of the totals on an
open one), then the identity; a step that fails is a 503 and the retry finishes the rest."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.adapters.store import StoreUnavailable, Tombstone
from backend.main import create_app
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import (
    FakeScheduler,
    FakeVerifier,
    ReadingStub,
    agree,
    auth,
    make_store,
    schema_errors,
    settled,
)
from .invariants import documents
from .test_robustness import FOUND_FALSE, FakeFactChecks

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
SCHED = {"Authorization": "Bearer sched-ok"}
# 12:00 in Kuala Lumpur, so a day later is another Malaysian day.
START = datetime(2026, 10, 12, 4, 0, tzinfo=UTC)


class Clock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now


class FlakyVerifier(FakeVerifier):
    """The identity provider fails the first `failures` deletions."""

    def __init__(self, failures=1):
        super().__init__()
        self.failures = failures

    def delete_user(self, uid):
        if self.failures:
            self.failures -= 1
            raise ConnectionError("identity provider unreachable")
        super().delete_user(uid)


def make(verifier=None, facts=None, agreed=True):
    """k = 20, so that one vote moves the rounded score. The facts fail at first, so a post stays
    due for a recheck, which can then find a verdict and close voting."""
    clock = Clock()
    verifier = verifier or FakeVerifier()
    app = create_app(
        Settings(firebase_project_id="test", crowd_k=20),
        verifier,
        store=make_store(),
        pipeline=Pipeline(reader=ReadingStub(), fact_checks=facts or FakeFactChecks("error")),
        scheduler=FakeScheduler(),
        clock=clock,
    )
    client = TestClient(app)
    if agreed:
        settled(agree(client))
    return client, verifier, clock


def store_of(client):
    return client.app.state.service.store


def vote(client, post_id, token, choice="real"):
    response = client.post(f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(token))
    assert response.status_code == 200, response.text
    return response.json()


def delete(client, token="tok-alice"):
    return client.delete("/me", headers=auth(token))


def with_reputation(client, uid, r, s):
    store = store_of(client)
    user = store.get_user(uid)
    user.r, user.s = r, s
    store.put_user(user)


def counted(record):
    return (
        record.real_weight,
        record.fake_weight,
        record.real_votes,
        record.fake_votes,
        record.score["trust_index"],
        record.score["blended_index"],
        record.crowd,
    )


def test_a_vote_on_a_closed_post_stays_anonymous_and_the_post_does_not_move():
    """4.1.4, FR-HS-5: on a post whose voting has closed the vote is written again without the
    account; the totals, the score and the history stay, so past scores still match it."""
    facts = FakeFactChecks("error")
    client, verifier, clock = make(facts=facts)
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    vote(client, post_id, "tok-alice")
    facts.mode, facts.found = "ok", FOUND_FALSE
    # A failed lookup is tried again the next day (table 4.9).
    clock.now = START + timedelta(days=1)
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    store = store_of(client)
    before = store.get_post(post_id)
    assert before.score["basis"] == "fact_check"
    history = client.get(f"/posts/{post_id}/history").json()
    cast = store.get_vote(post_id, "alice")

    assert delete(client).status_code == 204
    after = store.get_post(post_id)
    assert counted(after) == counted(before) and after.score == before.score
    assert client.get(f"/posts/{post_id}/history").json() == history
    assert store.get_vote(post_id, "alice") is None and store.votes_of("alice") == []
    [kept] = store.votes_of_post(post_id)
    assert (kept.uid, kept.anonymised) == (None, True)
    assert (kept.choice, kept.weight, kept.cast_at) == (cast.choice, cast.weight, cast.cast_at)
    assert verifier.deleted == ["alice"]


def test_a_vote_on_an_open_post_comes_out_of_the_totals_and_the_days_entry():
    """4.1.4: the totals, the counts and the score are what they were before the vote; the
    change accumulates on today's open votes entry; the vote is gone; the other vote is still
    counted to the thousandth (4.1.5)."""
    client, _, _ = make()
    with_reputation(client, "alice", 1, 0)  # 2/3, limited to 0.4: 400 thousandths
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    vote(client, post_id, "tok-bob")
    store = store_of(client)
    before = store.get_post(post_id)
    vote(client, post_id, "tok-alice")
    assert store.get_post(post_id).real_weight == 500 + 400

    assert delete(client).status_code == 204
    after = store.get_post(post_id)
    assert counted(after) == counted(before)
    assert type(after.real_weight) is int and after.real_weight == 500
    assert store.get_vote(post_id, "alice") is None
    assert [v.uid for v in store.votes_of_post(post_id)] == ["bob"]
    entries = store.entries_of(post_id)
    assert [(e.cause, e.before, e.after) for e in entries] == [
        ("first_check", None, 50),
        ("votes", 50, before.score["trust_index"]),
    ]
    assert (entries[1].chain_status, entries[1].real_votes, entries[1].fake_votes) == ("open", 1, 0)


def test_a_release_on_a_later_day_appends_a_votes_entry():
    """FR-HS-2: yesterday's votes entry closes and today's change is a new entry."""
    client, _, clock = make()
    with_reputation(client, "alice", 1, 0)
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    vote(client, post_id, "tok-bob")
    with_bob = store_of(client).get_post(post_id).score["trust_index"]
    both = vote(client, post_id, "tok-alice")["score"]["trust_index"]
    assert both > with_bob
    clock.now = START + timedelta(days=1)

    assert delete(client).status_code == 204
    entries = store_of(client).entries_of(post_id)
    assert [(e.cause, e.day, e.before, e.after) for e in entries] == [
        ("first_check", "2026-10-12", None, 50),
        ("votes", "2026-10-12", 50, both),
        ("votes", "2026-10-13", both, with_bob),
    ]
    assert entries[1].entry_hash is not None and entries[2].prev_hash == entries[1].entry_hash
    assert (entries[2].real_votes, entries[2].fake_votes) == (1, 0)


@pytest.mark.threat("reregister_revote")
def test_after_the_deletion_the_same_post_counts_one_vote_not_two():
    """Table 4.11: the person signs up again and votes on the post they had voted on; with the
    first vote taken out, one vote is counted."""
    client, verifier, _ = make()
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    vote(client, post_id, "tok-alice")
    row = client.get("/me/votes", headers=auth("tok-alice")).json()["votes"][0]
    assert row["post_id"] == post_id
    assert delete(client).status_code == 204
    assert verifier.deleted == ["alice"]
    again = vote(client, post_id, "tok-bob", "fake")
    assert (again["crowd"]["real_votes"], again["crowd"]["fake_votes"]) == (0, 1)
    assert client.get("/me/votes", headers=auth("tok-alice")).json() == {"votes": []}


def test_the_old_token_is_refused_and_the_record_is_not_made_again():
    """4.1.7, FR-VT-6: a token issued before the deletion finds the tombstone and is refused,
    and no call makes the account's record again; the tombstone holds two fields, 24 hours
    apart."""
    client, _, _ = make()
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    assert delete(client).status_code == 204
    refused = [
        client.get("/me", headers=auth("tok-alice")),
        client.post("/me/consent", json={"version": "1"}, headers=auth("tok-alice")),
        client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice")),
    ]
    for response in refused:
        assert response.status_code == 401, response.text
        assert response.json()["code"] == "unauthorized"
    store = store_of(client)
    tombstone = store.get_user("alice")
    assert isinstance(tombstone, Tombstone)
    assert tombstone == Tombstone("alice", "2026-10-12T04:00:00Z", "2026-10-13T04:00:00.000000Z")
    # As stored, the tombstone keeps nothing of the record it replaced: no email_verified either.
    # Only the field names are compared: Firestore keeps `expires_at` as a timestamp for the TTL.
    assert set(documents(store, "users")["alice"]) == {"deleted_at", "expires_at"}
    assert store.get_vote(post_id, "alice") is None
    assert store.get_post(post_id).real_votes == 0


def test_an_account_that_never_agreed_can_delete_itself():
    """An account with no record (it never agreed to the notice): the tombstone is written and
    the identity deleted."""
    client, verifier, _ = make(agreed=False)
    assert store_of(client).get_user("alice") is None
    assert delete(client).status_code == 204
    assert isinstance(store_of(client).get_user("alice"), Tombstone)
    assert verifier.deleted == ["alice"]


def test_an_identity_provider_failure_is_503_and_the_retry_ends_the_deletion():
    """4.1.7, table 4.9: the provider fails after the store's steps are done: 503 with
    Retry-After, counted; the retry finds the votes already handled and ends in 204."""
    verifier = FlakyVerifier(failures=1)
    client, _, _ = make(verifier=verifier)
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    vote(client, post_id, "tok-bob")
    vote(client, post_id, "tok-alice")
    service = client.app.state.service
    failures = service.metrics.snapshot().get("external_failure:error", 0)

    first = delete(client)
    assert first.status_code == 503 and first.json()["code"] == "service_unavailable"
    assert schema_errors("Error", first.json()) == []
    assert first.headers["Retry-After"] == str(service.settings.service_retry_after_s)
    assert service.metrics.snapshot()["external_failure:error"] == failures + 1
    store = store_of(client)
    assert store.get_post(post_id).real_votes == 1 and verifier.deleted == []
    # The first step was done before the provider failed: the record is already the tombstone.
    tombstone = store.get_user("alice")
    assert isinstance(tombstone, Tombstone)

    assert delete(client).status_code == 204
    # The retry runs from the start (4.1.7): it leaves the same tombstone, and makes no record.
    assert store.get_user("alice") == tombstone
    record = store.get_post(post_id)
    assert (record.real_votes, record.real_weight) == (1, 500)
    assert verifier.deleted == ["alice"]


def test_a_store_failure_halfway_is_503_and_the_retry_releases_the_rest():
    """4.1.7: the store fails on the second of three votes; the first stays released, and the
    retry, which starts over, releases the other two once each."""
    client, verifier, _ = make()
    posts = [client.post("/checks", json={"url": BUSES}).json()["post_id"]] + [
        client.post("/checks", json={"text": f"Claim number {n}."}).json()["post_id"]
        for n in range(2)
    ]
    for post_id in posts:
        vote(client, post_id, "tok-bob")
    totals = {post_id: counted(store_of(client).get_post(post_id)) for post_id in posts}
    for post_id in posts:
        vote(client, post_id, "tok-alice", "fake")
    store = store_of(client)
    service = client.app.state.service
    inner = store.transaction
    calls = []

    def failing(fn):
        calls.append(fn)
        if len(calls) == 2:
            raise StoreUnavailable("the store did not answer")
        return inner(fn)

    service.accounts.store.transaction = failing
    first = delete(client)
    assert first.status_code == 503 and first.json()["code"] == "service_unavailable"
    assert len(store.votes_of("alice")) == 2 and verifier.deleted == []
    service.accounts.store.transaction = inner

    assert delete(client).status_code == 204
    assert store.votes_of("alice") == []
    for post_id in posts:
        assert counted(store.get_post(post_id)) == totals[post_id], post_id
    assert verifier.deleted == ["alice"]


def test_a_verdict_settled_while_the_account_is_being_deleted_leaves_the_tombstone():
    """A recheck can apply a verdict after the tombstone is written and before the account's vote
    on that post is released. The settlement then finds the vote, but a tombstone has no
    reputation to change: it is not written over, the other voter is settled, and the retry keeps
    the vote anonymously, the post being closed by then."""
    facts = FakeFactChecks("error")
    client, _, clock = make(facts=facts)
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    vote(client, post_id, "tok-bob", "fake")
    vote(client, post_id, "tok-alice", "fake")
    store = store_of(client)
    inner = store.transaction

    def failing(fn):
        raise StoreUnavailable("the store did not answer")

    store.transaction = failing
    assert delete(client).status_code == 503
    store.transaction = inner
    tombstone = store.get_user("alice")
    assert isinstance(tombstone, Tombstone) and len(store.votes_of("alice")) == 1

    facts.mode, facts.found = "ok", FOUND_FALSE
    # A failed lookup is tried again the next day (table 4.9).
    clock.now = START + timedelta(days=1)
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    assert store.get_user("alice") == tombstone
    bob = store.get_user("bob")
    assert (bob.r, bob.s) == (3, 2)  # settled() gave 2 and 2; the verdict agreed with the vote

    assert delete(client).status_code == 204
    kept = sorted((v.uid or "", v.anonymised) for v in store.votes_of_post(post_id))
    assert kept == [("", True), ("bob", False)]
