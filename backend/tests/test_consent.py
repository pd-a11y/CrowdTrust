"""The record of consent to the privacy notice (4.1.7, table 4.3): POST /me/consent makes the
account's record with the notice's version and the server's time; GET /me returns the version;
a vote needs the record to hold the current version."""

import copy
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from backend.adapters.memory_store import MemoryStore
from backend.main import create_app
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import (
    USERS,
    FakeScheduler,
    FakeVerifier,
    ReadingStub,
    auth,
    make_store,
    schema_errors,
)
from .invariants import documents

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
START = datetime(2026, 10, 12, 12, 0, tzinfo=UTC)
# The fields of users/{uid} as table 4.3 lists them.
TABLE_4_3_USER_FIELDS = {
    "email",
    "email_verified",
    "display_name",
    "photo_url",
    "r",
    "s",
    "created_at",
    "privacy_notice_version",
    "consented_at",
    "disabled_at",
}


class Clock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now


def make(**settings):
    clock = Clock()
    app = create_app(
        Settings(firebase_project_id="test", **settings),
        FakeVerifier(),
        store=make_store(),
        pipeline=Pipeline(reader=ReadingStub()),
        scheduler=FakeScheduler(),
        clock=clock,
    )
    return TestClient(app), clock


def store_of(client):
    return client.app.state.service.store


def consent(client, version="1", token="tok-alice"):
    return client.post("/me/consent", json={"version": version}, headers=auth(token))


def test_consent_makes_the_account_with_the_version_and_the_servers_time():
    client, clock = make()
    clock.now = START + timedelta(minutes=5)
    response = consent(client)
    assert response.status_code == 204 and response.content == b""
    user = store_of(client).get_user("alice")
    assert (user.privacy_notice_version, user.consented_at) == ("1", "2026-10-12T12:05:00Z")
    assert user.created_at == "2026-10-12T12:05:00Z"
    assert (user.email, user.display_name) == ("alice@example.com", "Alice")
    me = client.get("/me", headers=auth("tok-alice")).json()
    assert schema_errors("User", me) == []
    assert me["privacy_notice_version"] == "1" and me["created_at"] == "2026-10-12T12:05:00Z"


def test_an_unverified_account_may_agree_before_it_verifies():
    client, _ = make()
    assert consent(client, token="tok-unverified").status_code == 204
    assert store_of(client).get_user("carol").privacy_notice_version == "1"


def test_a_wrong_version_or_a_malformed_body_is_400_and_writes_nothing():
    client, _ = make()
    for body in (
        {"version": "2"},
        {"version": ""},
        {"version": "1" * 33},
        {},
        {"version": "1", "consented_at": "2020-01-01T00:00:00Z"},
        {"version": 1},
    ):
        response = client.post("/me/consent", json=body, headers=auth("tok-alice"))
        assert response.status_code == 400, body
        assert response.json()["code"] == "invalid_request"
        assert schema_errors("Error", response.json()) == []
    assert store_of(client).get_user("alice") is None


def test_consent_needs_a_token():
    client, _ = make()
    response = client.post("/me/consent", json={"version": "1"})
    assert response.status_code == 401 and response.json()["code"] == "unauthorized"


def test_agreeing_again_to_the_same_version_keeps_the_first_time():
    client, clock = make()
    consent(client)
    clock.now = START + timedelta(days=2)
    assert consent(client).status_code == 204
    assert store_of(client).get_user("alice").consented_at == "2026-10-12T12:00:00Z"


def test_a_new_notice_replaces_version_and_time_and_the_old_version_is_400():
    client, clock = make()
    consent(client)
    service = client.app.state.service
    service.accounts.settings = replace(service.accounts.settings, privacy_notice_version="2")
    clock.now = START + timedelta(days=3)
    assert consent(client, "1").status_code == 400
    assert consent(client, "2").status_code == 204
    user = store_of(client).get_user("alice")
    assert (user.privacy_notice_version, user.consented_at) == ("2", "2026-10-15T12:00:00Z")
    assert user.created_at == "2026-10-12T12:00:00Z"


def test_before_consent_me_answers_from_the_token_and_nothing_is_stored():
    client, _ = make()
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    assert client.get(f"/posts/{post_id}", headers=auth("tok-alice")).status_code == 200
    me = client.get("/me", headers=auth("tok-alice")).json()
    assert schema_errors("User", me) == []
    assert me == {
        "uid": "alice",
        "email": "alice@example.com",
        "email_verified": True,
        "display_name": None,
        "photo_url": None,
        "reputation": 0.5,
        "is_new_account": True,
        "record": {"new_account": True, "matched": 0, "missed": 0},
        "created_at": None,
        "privacy_notice_version": None,
    }
    assert store_of(client).get_user("alice") is None


def test_a_vote_without_consent_is_403_writes_nothing_and_counts_against_the_limit():
    client, _ = make()
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    url = f"/posts/{post_id}/vote"
    refused = client.post(url, json={"vote": "real"}, headers=auth("tok-alice"))
    assert refused.status_code == 403 and refused.json()["code"] == "consent_required"
    assert schema_errors("Error", refused.json()) == []
    store = store_of(client)
    assert store.get_vote(post_id, "alice") is None and store.get_user("alice") is None
    assert store.get_post(post_id).real_votes == 0
    assert len(client.get(f"/posts/{post_id}/history").json()["entries"]) == 1
    # Nine more refusals use up the minute's ten votes (FR-VT-4).
    for _ in range(9):
        client.post(url, json={"vote": "real"}, headers=auth("tok-alice"))
    consent(client)
    limited = client.post(url, json={"vote": "real"}, headers=auth("tok-alice"))
    assert limited.status_code == 429


def test_the_email_rule_comes_before_the_consent_rule():
    client, _ = make()
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    response = client.post(
        f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-unverified")
    )
    assert response.json()["code"] == "email_not_verified"


def test_a_vote_after_consent_counts():
    client, _ = make()
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    consent(client)
    voted = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    assert voted.status_code == 200 and voted.json()["crowd"]["real_votes"] == 1


def assert_refused_for_consent(client, post_id, token="tok-alice"):
    """The vote is 403 consent_required and writes nothing: no vote, no history entry, and the
    post's and the account's documents as they were."""
    store, uid = store_of(client), USERS[token].uid

    def state():
        return (
            copy.deepcopy(documents(store, "posts")),
            copy.deepcopy(documents(store, "users")),
            copy.deepcopy(documents(store, "votes")),
            len(store.entries_of(post_id)),
        )

    before = state()
    refused = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth(token))
    assert refused.status_code == 403 and refused.json()["code"] == "consent_required"
    assert schema_errors("Error", refused.json()) == []
    assert state() == before and store.get_vote(post_id, uid) is None


def test_an_account_that_agreed_to_an_older_notice_is_refused_until_it_agrees_again():
    client, _ = make()
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    consent(client)
    service = client.app.state.service
    # The notice moves to version 2 for the accounts and for the votes alike.
    for use_case in (service.accounts, service.votes):
        use_case.settings = replace(use_case.settings, privacy_notice_version="2")
    assert_refused_for_consent(client, post_id)
    assert client.get("/me", headers=auth("tok-alice")).json()["privacy_notice_version"] == "1"
    # The same vote counts once the account agrees to the notice in force.
    assert consent(client, "2").status_code == 204
    voted = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    assert voted.status_code == 200 and voted.json()["crowd"]["real_votes"] == 1


def test_any_version_but_the_current_one_is_refused():
    """No version at all, a version that only begins like the current one, and one the service is
    behind (a rollback): the current one is asked for, neither an older nor a newer."""
    client, _ = make(privacy_notice_version="2")
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    consent(client, "2")
    store = store_of(client)
    for version in (None, "", "1", "20", "3"):
        user = store.get_user("alice")
        user.privacy_notice_version = version
        store.put_user(user)
        assert_refused_for_consent(client, post_id)


def test_the_email_rule_comes_before_an_older_consent():
    client, _ = make()
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    consent(client, token="tok-unverified")
    votes = client.app.state.service.votes
    votes.settings = replace(votes.settings, privacy_notice_version="2")
    response = client.post(
        f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-unverified")
    )
    assert response.json()["code"] == "email_not_verified"


# ------------------------------------------------------------------ email_verified (table 4.3)


def token_says(monkeypatch, token, verified):
    """From now on the ID token `token` carries email_verified = `verified`, as a token issued
    after the account verified its email (or, for the reverse, one the provider re-issued)."""
    monkeypatch.setitem(USERS, token, replace(USERS[token], email_verified=verified))


def stored_user(client, uid):
    """users/{uid} as it is stored, without the record around it, copied so that a later write
    cannot change it."""
    return copy.deepcopy(documents(store_of(client), "users")[uid])


def test_the_stored_document_holds_table_4_3s_fields_and_the_uid():
    client, _ = make()
    consent(client)
    consent(client, token="tok-unverified")
    for uid in ("alice", "carol"):
        assert set(stored_user(client, uid)) == TABLE_4_3_USER_FIELDS | {"uid"}


def test_a_record_stored_without_the_field_reads_as_not_verified():
    """A users document with no email_verified, one stored before the field was kept, reads as
    False: not known to be verified. GET /me still answers the token's value."""
    client, _ = make()
    consent(client)
    store = store_of(client)
    without = stored_user(client, "alice")
    assert without.pop("email_verified") is True
    if isinstance(store, MemoryStore):
        store.users["alice"] = without
    else:
        store._col("users").document("alice").set(without)
    assert "email_verified" not in stored_user(client, "alice")
    assert store.get_user("alice").email_verified is False
    assert client.get("/me", headers=auth("tok-alice")).json()["email_verified"] is True


def test_the_agreement_stores_the_tokens_email_verified_and_a_new_one_updates_it(monkeypatch):
    client, _ = make()
    consent(client, token="tok-unverified")
    consent(client)
    assert stored_user(client, "carol")["email_verified"] is False
    assert stored_user(client, "alice")["email_verified"] is True
    # A new notice: each account agrees again, with a token whose value has changed since.
    service = client.app.state.service
    service.accounts.settings = replace(service.accounts.settings, privacy_notice_version="2")
    token_says(monkeypatch, "tok-unverified", True)
    token_says(monkeypatch, "tok-alice", False)
    assert consent(client, "2", "tok-unverified").status_code == 204
    assert consent(client, "2").status_code == 204
    assert stored_user(client, "carol")["email_verified"] is True
    assert stored_user(client, "alice")["email_verified"] is False


def test_me_answers_the_tokens_email_verified_not_the_records_and_writes_nothing(monkeypatch):
    client, _ = make()
    consent(client, token="tok-unverified")
    consent(client)
    # Each token now says the opposite of what its account's record keeps.
    token_says(monkeypatch, "tok-unverified", True)
    token_says(monkeypatch, "tok-alice", False)
    before = {uid: stored_user(client, uid) for uid in ("alice", "carol")}
    carol = client.get("/me", headers=auth("tok-unverified")).json()
    alice = client.get("/me", headers=auth("tok-alice")).json()
    assert (carol["email_verified"], alice["email_verified"]) == (True, False)
    assert {uid: stored_user(client, uid) for uid in ("alice", "carol")} == before
    assert (before["carol"]["email_verified"], before["alice"]["email_verified"]) == (False, True)
