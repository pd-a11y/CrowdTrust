import copy
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.pipeline.crowd_module import CrowdModule
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import USERS, ReadingStub, agree, auth, make_store, settled
from .invariants import documents
from .test_check_life import CountingStore
from .test_settlement import recheck, three_votes

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
CROWD_NUMBERS = ("weight", "real_share", "n_eff", "real_votes", "fake_votes")


def checked(client):
    return client.post("/checks", json={"url": BUSES}).json()["post_id"]


def test_crowd_numbers_are_hidden_until_this_user_votes(client):
    post_id = checked(client)
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    bob = client.get(f"/posts/{post_id}", headers=auth("tok-bob")).json()
    assert all(bob["crowd"][k] is None for k in CROWD_NUMBERS)
    assert [i["factor"] for i in bob["reasons"]["items"]] == ["content"]
    assert bob["crowd"]["can_vote"] is True
    alice = client.get(f"/posts/{post_id}", headers=auth("tok-alice")).json()
    assert alice["crowd"]["user_vote"] == "real" and alice["crowd"]["real_votes"] == 1
    assert alice["crowd"]["cannot_vote_reason"] == "already_voted"
    assert "crowd" in [i["factor"] for i in alice["reasons"]["items"]]


def test_before_any_vote_the_reason_is_no_votes(client):
    post_id = checked(client)
    crowd = client.get(f"/posts/{post_id}").json()["crowd"]
    assert crowd["low_weight_reason"] == "no_votes" and crowd["cannot_vote_reason"] == "signed_out"


@pytest.mark.threat("coordinated_voting")
def test_voting_needs_a_verified_account_and_counts_once(client):
    post_id = checked(client)
    url = f"/posts/{post_id}/vote"
    assert client.post(url, json={"vote": "real"}).status_code == 401
    assert (
        client.post(url, json={"vote": "real"}, headers=auth("tok-unverified")).json()["code"]
        == "email_not_verified"
    )
    first = client.post(url, json={"vote": "fake"}, headers=auth("tok-bob"))
    assert first.status_code == 200 and first.json()["crowd"]["user_vote"] == "fake"
    again = client.post(url, json={"vote": "real"}, headers=auth("tok-bob"))
    assert again.status_code == 409 and again.json()["code"] == "already_voted"


def test_a_new_accounts_weight_is_capped(client):
    post_id = checked(client)
    crowd = client.post(
        f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice")
    ).json()["crowd"]
    assert crowd["n_eff"] == 0.2


def test_an_account_with_no_settled_vote_is_new_however_old_its_record(client):
    """C.2, FR-VT-3: new means no vote of the account settled yet (r = s = 0), not an age; a
    record made a year ago is still capped, and GET /me says it is new."""
    store = client.app.state.service.store
    alice = store.get_user("alice")
    alice.created_at = "2025-10-01T00:00:00Z"
    store.put_user(alice)
    assert client.get("/me", headers=auth("tok-alice")).json()["is_new_account"] is True
    post_id = checked(client)
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    vote = store.get_vote(post_id, "alice")
    assert (vote.weight, vote.reputation_at_cast) == (200, 500)


@pytest.mark.parametrize(
    "right, wrong, weight",
    [
        (0, 0, 0.2),
        (0, 1, 0.2),  # a wrong vote does not raise the weight
        (1, 0, 0.4),
        (1, 1, 0.4),
        (2, 0, 0.6),
        (3, 0, 0.8),  # from here the reputation is the smaller of the two
        (10, 0, 11 / 12),
    ],
)
def test_the_weight_limit_rises_by_the_cap_with_each_right_vote(right, wrong, weight):
    """FR-VT-3: min(reputation, cap x (r + 1)), with the cap of 0.2."""
    assert CrowdModule().vote_weight(right, wrong, 0.2) == pytest.approx(weight)


def test_one_right_vote_raises_the_limit_to_twice_the_cap(client):
    """C.2, FR-VT-3: one right vote (r = 1) and the account is no longer new; its reputation is
    (1 + 1) / (1 + 0 + 2) = 2/3, kept as 667 thousandths (4.1.5), and its vote weighs 0.4."""
    store = client.app.state.service.store
    alice = store.get_user("alice")
    alice.r = 1
    store.put_user(alice)
    me = client.get("/me", headers=auth("tok-alice")).json()
    assert me["is_new_account"] is False and me["reputation"] == 2 / 3
    post_id = checked(client)
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    vote = store.get_vote(post_id, "alice")
    assert (vote.weight, vote.reputation_at_cast) == (400, 667)
    assert store.get_post(post_id).real_weight == 400


def test_votes_change_the_score_and_log_one_entry_a_day(verifier):
    app = create_app(
        # k = 20, so that each of the two votes moves the rounded score (with the default 40,
        # the second vote moves it by less than one point).
        Settings(crowd_k=20),
        verifier,
        store=make_store(),
        pipeline=Pipeline(reader=ReadingStub()),
    )
    # Accounts no longer new, so each vote weighs 0.5 (C.2).
    client = settled(agree(TestClient(app)))
    post_id = checked(client)
    scores = [
        client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth(t)).json()[
            "score"
        ]["trust_index"]
        for t in ("tok-alice", "tok-bob")
    ]
    assert scores == [51, 52]
    entries = client.get(f"/posts/{post_id}/history").json()["entries"]
    assert [(e["cause"], e["before"], e["after"]) for e in entries] == [
        ("votes", 50, 52),
        ("first_check", None, 50),
    ]


def test_votes_are_limited_to_10_a_minute(client):
    ids = [
        client.post("/checks", json={"text": f"Claim number {i}."}).json()["post_id"]
        for i in range(11)
    ]
    codes = [
        client.post(
            f"/posts/{i}/vote", json={"vote": "real"}, headers=auth("tok-alice")
        ).status_code
        for i in ids
    ]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_my_votes_lists_the_post_with_its_score(client):
    post_id = checked(client)
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    row = client.get("/me/votes", headers=auth("tok-alice")).json()["votes"][0]
    assert (row["post_id"], row["trust_index"], row["band"]) == (post_id, 50, "uncertain")


def test_a_disabled_accounts_vote_is_refused_and_writes_nothing(client):
    """C.2: an account disabled after its votes were voided is refused as unauthorized, its old
    token too, and the vote writes nothing."""
    store = client.app.state.service.store
    alice = store.get_user("alice")
    alice.disabled_at = "2026-10-14T12:00:00Z"
    store.put_user(alice)
    post_id = checked(client)
    refused = client.post(
        f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice")
    )
    assert refused.status_code == 401 and refused.json()["code"] == "unauthorized"
    assert store.get_vote(post_id, "alice") is None
    record = store.get_post(post_id)
    assert (record.real_votes, record.real_weight, record.history_seq) == (0, 0, 1)
    assert store.get_user("alice") == alice


def test_me_reports_google_details_only_for_google(client):
    alice = client.get("/me", headers=auth("tok-alice")).json()
    bob = client.get("/me", headers=auth("tok-bob")).json()
    assert alice["display_name"] == "Alice" and bob["display_name"] is None
    assert alice["reputation"] == 0.5 and alice["is_new_account"] is True


def test_needs_votes_lists_uncertain_posts_fewest_votes_first(client):
    a = checked(client)
    b = client.post("/checks", json={"url": BUSES.replace("1845", "18451")}).json()["post_id"]
    client.post(f"/posts/{a}/vote", json={"vote": "real"}, headers=auth("tok-bob"))
    posts = client.get("/needs-votes", headers=auth("tok-alice")).json()["posts"]
    assert [p["post_id"] for p in posts] == [b, a]
    assert client.get("/needs-votes").status_code == 401


def test_needs_votes_never_lists_pasted_text(client):
    """4.1.3: pasted text may hold a third party's personal data, so it is not listed, however
    uncertain; an uncertain post read from X is."""
    x_post = checked(client)
    body = {"text": "The ferry runs every 15 minutes."}
    pasted = client.post("/checks", json=body).json()["result"]
    assert pasted["score"]["band"] == "uncertain" and pasted["post"]["read_via"] == "pasted"
    assert client.get(f"/posts/{x_post}").json()["score"]["band"] == "uncertain"
    posts = client.get("/needs-votes", headers=auth("tok-alice")).json()["posts"]
    assert [p["post_id"] for p in posts] == [x_post]
    store = client.app.state.service.store
    assert store.get_post(pasted["post"]["post_id"]).needs_votes is False


class TenthsCrowd(CrowdModule):
    """An account's reputation is r tenths, so three accounts can weigh 0.1, 0.2 and 0.3."""

    def reputation(self, r, s):
        return r / 10 if r else super().reputation(r, s)


def test_weights_are_whole_thousandths_and_add_up_alike_in_any_order(verifier):
    """4.1.5: 0.1 + 0.2 + 0.3 and 0.3 + 0.2 + 0.1 differ as floats; as thousandths the stored
    totals, and so the score, are the same in either order."""
    assert 0.1 + 0.2 + 0.3 != 0.3 + 0.2 + 0.1
    tokens = {"tok-alice": 1, "tok-bob": 2, "tok-participant": 3}

    def cast(order):
        app = create_app(
            Settings(firebase_project_id="test"),
            verifier,
            store=make_store(),
            pipeline=Pipeline(reader=ReadingStub(), crowd=TenthsCrowd()),
        )
        client = agree(TestClient(app))
        store = app.state.service.store
        for token, r in tokens.items():
            user = store.get_user(verifier.verify(token).uid)
            user.r = r
            store.put_user(user)
        post_id = checked(client)
        for token in order:
            response = client.post(
                f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth(token)
            )
            assert response.status_code == 200, response.text
        record = store.get_post(post_id)
        vote = store.get_vote(post_id, "alice")
        return record, vote, client.get(f"/posts/{post_id}").json()["score"]

    forward, alice, score = cast(list(tokens))
    backward, _, score_back = cast(list(reversed(tokens)))
    assert type(alice.weight) is int and alice.weight == 100
    assert type(alice.reputation_at_cast) is int and alice.reputation_at_cast == 100
    assert type(forward.real_weight) is int and forward.real_weight == backward.real_weight == 600
    assert forward.fake_weight == backward.fake_weight == 0
    assert score["trust_index"] == score_back["trust_index"]
    assert forward.crowd == backward.crowd


def test_the_score_writer_keeps_has_votes(client):
    """Table 4.3, C.1: has_votes, for the recheck's order, is written with the score."""
    store = client.app.state.service.store
    post_id = checked(client)
    assert store.get_post(post_id).has_votes is False
    client.post(f"/posts/{post_id}/vote", json={"vote": "fake"}, headers=auth("tok-bob"))
    assert store.get_post(post_id).has_votes is True


# ------------------------------------------------------------------ email_verified (table 4.3)
# The account's record keeps the token's email_verified as the service last saw it. The token
# decides the vote; the vote brings the record up to date when the two differ.

SECOND = BUSES.replace("1845", "18451")


def token_says(monkeypatch, token, verified):
    """From now on the ID token `token` carries email_verified = `verified`."""
    monkeypatch.setitem(USERS, token, replace(USERS[token], email_verified=verified))


def stored_user(store, uid):
    """users/{uid} as it is stored, copied so that a later write cannot change it."""
    return copy.deepcopy(documents(store, "users")[uid])


def counted_client(verifier):
    """A client on a store that counts its reads and writes (memory only). The accounts are no
    longer new and k is 20, so each vote moves the rounded score and writes a history entry."""
    store = CountingStore()
    app = create_app(
        Settings(firebase_project_id="test", crowd_k=20),
        verifier,
        store=store,
        pipeline=Pipeline(reader=ReadingStub()),
    )
    return settled(agree(TestClient(app))), store


def counted_vote(client, store, post_id, token):
    """One vote, and the reads and writes of documents it made."""
    store.reset()
    response = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth(token))
    assert response.status_code == 200, response.text
    return store.reads, store.writes


VOTE_READS = ["get_user", "get_post", "get_vote", "get_entry"]
VOTE_WRITES = ["append_history", "put_vote", "put_post"]


def test_a_vote_brings_the_records_email_verified_up_to_date(client, monkeypatch):
    """An account that agreed before it verified its email has False on its record; its first
    vote with a verified token counts and writes True; its next vote leaves the record as it
    is."""
    store = client.app.state.service.store
    assert stored_user(store, "carol")["email_verified"] is False
    token_says(monkeypatch, "tok-unverified", True)
    first, second = checked(client), client.post("/checks", json={"url": SECOND}).json()["post_id"]
    voted = client.post(
        f"/posts/{first}/vote", json={"vote": "real"}, headers=auth("tok-unverified")
    )
    assert voted.status_code == 200 and voted.json()["crowd"]["real_votes"] == 1
    after_first = stored_user(store, "carol")
    assert after_first["email_verified"] is True
    again = client.post(
        f"/posts/{second}/vote", json={"vote": "fake"}, headers=auth("tok-unverified")
    )
    assert again.status_code == 200
    assert stored_user(store, "carol") == after_first


def test_a_vote_writes_the_users_document_only_when_its_value_changes(verifier, monkeypatch):
    """4.1.4, C.1: a vote reads four documents and writes three. The account's record is a fourth
    write on the one vote whose token's email_verified differs from the record's, and on no
    other."""
    client, store = counted_client(verifier)
    first, second = checked(client), client.post("/checks", json={"url": SECOND}).json()["post_id"]
    # Alice agreed with a verified token: her record already agrees, and her vote does not write it.
    assert counted_vote(client, store, first, "tok-alice") == (VOTE_READS, VOTE_WRITES)
    # Carol agreed before she verified; her first vote with a verified token writes the record once.
    token_says(monkeypatch, "tok-unverified", True)
    assert counted_vote(client, store, first, "tok-unverified") == (
        VOTE_READS,
        ["put_entry", "put_vote", "put_post", "put_user"],
    )
    assert counted_vote(client, store, second, "tok-unverified") == (VOTE_READS, VOTE_WRITES)


def test_an_unverified_token_is_refused_and_the_record_is_not_written(client):
    store = client.app.state.service.store
    before = stored_user(store, "carol")
    post_id = checked(client)
    refused = client.post(
        f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-unverified")
    )
    assert refused.status_code == 403 and refused.json()["code"] == "email_not_verified"
    assert store.get_vote(post_id, "carol") is None
    assert stored_user(store, "carol") == before


def test_the_settlement_keeps_the_records_email_verified():
    """C.6: the settlement writes the account's record for its counts and leaves every other
    field as it was."""
    client, _, _ = three_votes()
    store = client.app.state.service.store
    before = stored_user(store, "user1")
    assert before["email_verified"] is True
    assert recheck(client)["processed"] == 1
    # user1 voted real on a false claim: one more wrong vote, and nothing else changes.
    assert stored_user(store, "user1") == {**before, "s": before["s"] + 1}
