import pytest
from fastapi.testclient import TestClient

from backend.api.verifier import (
    FirebaseVerifier,
    InvalidToken,
    VerifierUnavailable,
    participant_of,
)
from backend.main import create_app
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import (
    USERS,
    FakeScheduler,
    FakeVerifier,
    ReadingStub,
    agree,
    auth,
    count_documents,
    make_store,
    schema_errors,
    still_clock,
)


def test_firebase_rejects_a_malformed_token_without_a_key_file():
    with pytest.raises(InvalidToken):
        FirebaseVerifier("crowdtrust-test").verify("not-a-jwt")


def test_the_participant_number_comes_from_the_tokens_custom_claim():
    """4.1.7: the test accounts carry their participant number as the claim `participant`."""
    assert participant_of({"participant": "P07"}) == "P07"
    assert participant_of({"participant": 7}) == "7"
    for claims in ({}, {"participant": None}, {"participant": ""}, {"participant": True}):
        assert participant_of(claims) is None
    assert participant_of({"participant": {"id": 7}}) is None


def test_a_participant_number_that_cannot_be_part_of_a_document_key_is_no_participant(caplog):
    """The number is part of the key feedback/{post_id}__{participant}: letters, digits, - and _."""
    assert participant_of({"participant": " p-07_b "}) == "p-07_b"
    for value in ("P/07", "P 07", "P07__x:1/..", "x" * 33, 7.5):
        assert participant_of({"participant": value}) is None, value
    assert "participant claim ignored" in caplog.text
    assert "P/07" not in caplog.text


def test_deleting_an_identity_that_no_longer_exists_counts_as_deleted():
    """4.1.7: a retry of DELETE /me after a lost answer finds the Firebase account gone and ends;
    any other failure of the identity provider still reaches the service, which answers 503."""
    from firebase_admin import auth

    class Auth:
        UserNotFoundError = auth.UserNotFoundError

        def __init__(self, error):
            self.error = error

        def delete_user(self, uid, app=None):
            raise self.error

    verifier = FirebaseVerifier("crowdtrust-test")
    verifier._firebase = lambda: (Auth(auth.UserNotFoundError("no such user")), None)
    verifier.delete_user("alice")
    verifier._firebase = lambda: (Auth(ConnectionError("unreachable")), None)
    with pytest.raises(ConnectionError):
        verifier.delete_user("alice")


def test_firebase_keys_that_cannot_be_fetched_are_not_an_invalid_token():
    """Table 4.9: Firebase Admin raises CertificateFetchError when Google's public keys cannot be
    fetched; that is the identity provider being away, not a wrong token."""
    from firebase_admin import auth

    class Auth:
        CertificateFetchError = auth.CertificateFetchError

        def __init__(self, error):
            self.error = error

        def verify_id_token(self, token, app=None):
            raise self.error

    verifier = FirebaseVerifier("crowdtrust-test")
    unreachable = auth.CertificateFetchError("keys unreachable", cause=None)
    verifier._firebase = lambda: (Auth(unreachable), None)
    with pytest.raises(VerifierUnavailable):
        verifier.verify("a sample value")
    expired = auth.ExpiredIdTokenError("Token expired", cause=None)
    verifier._firebase = lambda: (Auth(expired), None)
    with pytest.raises(InvalidToken):
        verifier.verify("a sample value")


# ---- through the API: a verifier whose keys cannot be fetched (table 4.9)


class KeysAway(FakeVerifier):
    """The conftest users' tokens are good, but while `away` no token can be verified; a token
    that is not a user's is wrong either way."""

    def __init__(self):
        super().__init__()
        self.away = False

    def verify(self, token):
        if token not in USERS:
            raise InvalidToken(token)
        if self.away:
            raise VerifierUnavailable("the keys cannot be fetched")
        return USERS[token]


@pytest.fixture
def away():
    verifier = KeysAway()
    app = create_app(
        Settings(firebase_project_id="test"),
        verifier,
        store=make_store(),
        pipeline=Pipeline(reader=ReadingStub()),
        scheduler=FakeScheduler(),
        clock=still_clock(),
    )
    return agree(TestClient(app)), verifier


BUSES = "https://x.com/sample_city_news/status/1845000000000000000"


def test_a_vote_while_the_keys_cannot_be_fetched_is_503_and_writes_nothing(away):
    client, verifier = away
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    verifier.away = True
    response = client.post(
        f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice")
    )
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "service_unavailable"
    assert response.json()["retry_after"] >= 1 and "Retry-After" in response.headers
    assert schema_errors("Error", response.json()) == []
    store = client.app.state.service.store
    assert count_documents(store, "votes") == 0
    assert store.get_post(post_id).real_votes == 0
    metrics = client.app.state.service.metrics.snapshot()
    assert metrics["external_failure:keys"] == 1
    verifier.away = False
    response = client.post(
        f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice")
    )
    assert response.status_code == 200


def test_a_post_read_while_the_keys_cannot_be_fetched_is_the_signed_out_answer(away):
    client, verifier = away
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    verifier.away = True
    response = client.get(f"/posts/{post_id}", headers=auth("tok-alice"))
    assert response.status_code == 200, response.text
    crowd = response.json()["crowd"]
    assert crowd["user_vote"] is None and crowd["real_votes"] is None
    assert crowd["cannot_vote_reason"] == "signed_out"
    assert client.app.state.service.metrics.snapshot()["external_failure:keys"] == 1


def test_a_wrong_token_is_still_401_while_the_keys_cannot_be_fetched(away):
    client, verifier = away
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    for down in (False, True):
        verifier.away = down
        vote = client.post(
            f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-nobody")
        )
        read = client.get(f"/posts/{post_id}", headers=auth("tok-nobody"))
        assert (vote.status_code, read.status_code) == (401, 401), down
        assert vote.json()["code"] == read.json()["code"] == "unauthorized"
