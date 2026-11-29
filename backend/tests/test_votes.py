from fastapi.testclient import TestClient

from backend.main import create_app
from backend.pipeline.crowd_module import CrowdModule
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import ReadingStub, agree, auth, make_store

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


def test_votes_change_the_score_and_log_one_entry_a_day(verifier):
    app = create_app(
        # k = 20, so that each of the two votes moves the rounded score (with the default 40,
        # the second vote moves it by less than one point).
        Settings(new_account_days=0, crowd_k=20),
        verifier,
        store=make_store(),
        pipeline=Pipeline(reader=ReadingStub()),
    )
    client = agree(TestClient(app))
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


def test_deleting_the_account_keeps_its_votes_anonymously(client, verifier):
    post_id = checked(client)
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    row = client.get("/me/votes", headers=auth("tok-alice")).json()["votes"][0]
    assert (row["post_id"], row["trust_index"], row["band"]) == (post_id, 50, "uncertain")
    assert client.delete("/me", headers=auth("tok-alice")).status_code == 204
    assert verifier.deleted == ["alice"]
    bob = client.post(
        f"/posts/{post_id}/vote", json={"vote": "fake"}, headers=auth("tok-bob")
    ).json()
    assert bob["crowd"]["real_votes"] == 1 and bob["crowd"]["fake_votes"] == 1


def test_me_reports_google_details_only_for_google(client):
    alice = client.get("/me", headers=auth("tok-alice")).json()
    bob = client.get("/me", headers=auth("tok-bob")).json()
    assert alice["display_name"] == "Alice" and bob["display_name"] is None
    assert alice["reputation"] == 0.5 and alice["is_new_account"] is True


def test_needs_votes_lists_uncertain_posts_fewest_votes_first(client):
    a = checked(client)
    b = client.post("/checks", json={"text": "The ferry runs every 15 minutes."}).json()["post_id"]
    client.post(f"/posts/{a}/vote", json={"vote": "real"}, headers=auth("tok-bob"))
    posts = client.get("/needs-votes", headers=auth("tok-alice")).json()["posts"]
    assert [p["post_id"] for p in posts] == [b, a]
    assert client.get("/needs-votes").status_code == 401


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
            Settings(firebase_project_id="test", new_account_days=0),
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
