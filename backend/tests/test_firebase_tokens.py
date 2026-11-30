"""The real verifier of Firebase ID tokens, through the API (system design 4.1.7, table 4.12:
NFR-SC-1, and the tests beside the table in 4.3.3).

The tokens are signed in the test with a key made for it, and the library that checks them reads
that key's certificate instead of Google's (signed_tokens.py), so everything else is the
library's own check: the header's algorithm and key id, the signature, the issuer, the audience
and the expiry. A good token is accepted; each kind of bad one is 401 `unauthorized` on a route
that needs an account, and leaves the store as it was.
"""

import pytest
from fastapi.testclient import TestClient

from backend.api.verifier import FirebaseVerifier
from backend.main import create_app
from backend.pipeline.pipeline import Pipeline

from .conftest import auth, make_store
from .signed_tokens import (
    GoogleKeys,
    certificate_of,
    claims_of,
    forget_firebase_app,
    new_key,
    signed,
    unsigned,
)
from .test_robustness import STEADY, FakeFactChecks, FakeGate, FakeMachine, FakeReader
from .whole_store import held

PROJECT = "crowdtrust-test"
KID = "test-key-1"
UID, EMAIL = "erin", "erin@example.com"


@pytest.fixture(scope="module")
def key():
    return new_key()


@pytest.fixture(scope="module")
def other_key():
    return new_key()


@pytest.fixture
def google(monkeypatch, key):
    """Google's certificates replaced by the test key's; the emulator's address is unset, since
    with it the library skips the signature's check (that is the emulator's own test)."""
    monkeypatch.delenv("FIREBASE_AUTH_EMULATOR_HOST", raising=False)
    keys = GoogleKeys({KID: certificate_of(key)})
    keys.install(monkeypatch)
    forget_firebase_app()
    yield keys
    forget_firebase_app()
    assert keys.stray == [], "a test reached an address outside the machine"


@pytest.fixture
def client(google):
    """The app with the real FirebaseVerifier for PROJECT, and the stand-in dependencies."""
    pipeline = Pipeline(
        reader=FakeReader(), gate=FakeGate(), fact_checks=FakeFactChecks(), machine=FakeMachine()
    )
    app = create_app(
        STEADY,
        FirebaseVerifier(PROJECT),
        store=make_store(),
        pipeline=pipeline,
    )
    return TestClient(app, raise_server_exceptions=False)


def good_token(key) -> str:
    return signed(key, KID, claims_of(PROJECT, UID, EMAIL))


def test_a_token_signed_by_the_key_whose_certificate_google_publishes_is_accepted(
    client, google, key
):
    token = good_token(key)
    me = client.get("/me", headers=auth(token))
    assert me.status_code == 200, me.text
    assert (me.json()["uid"], me.json()["email"], me.json()["email_verified"]) == (
        UID,
        EMAIL,
        True,
    )
    assert google.fetched >= 1


# Each bad token, from the key of the test, another key or none, and the claims of a good one.
def expired(key, other_key):
    return signed(key, KID, claims_of(PROJECT, UID, EMAIL, age_s=2 * 3600))


def another_audience(key, other_key):
    claims = claims_of(PROJECT, UID, EMAIL)
    claims["aud"] = "another-project"
    return signed(key, KID, claims)


def another_project(key, other_key):
    claims = claims_of(PROJECT, UID, EMAIL)
    claims["iss"] = "https://securetoken.google.com/another-project"
    return signed(key, KID, claims)


def algorithm_none(key, other_key):
    return unsigned(KID, claims_of(PROJECT, UID, EMAIL))


def unknown_key_id(key, other_key):
    return signed(key, "no-such-key", claims_of(PROJECT, UID, EMAIL))


def signed_with_another_key(key, other_key):
    return signed(other_key, KID, claims_of(PROJECT, UID, EMAIL))


BAD_TOKENS = [
    expired,
    another_audience,
    another_project,
    algorithm_none,
    unknown_key_id,
    signed_with_another_key,
]


@pytest.mark.threat("forged_requests")
@pytest.mark.parametrize("bad", BAD_TOKENS, ids=lambda f: f.__name__)
def test_a_bad_token_is_401_and_writes_nothing(client, key, other_key, bad):
    good = auth(good_token(key))
    version = client.app.state.service.settings.privacy_notice_version
    assert client.post("/me/consent", json={"version": version}, headers=good).status_code == 204
    post_id = client.post("/checks", json={"text": "City buses are free on weekends."})
    post_id = post_id.json()["post_id"]
    store = client.app.state.service.store
    before = held(store)

    token = auth(bad(key, other_key))
    calls = [
        client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=token),
        client.post("/me/consent", json={"version": version}, headers=token),
        client.get("/me", headers=token),
        client.delete("/me", headers=token),
    ]
    for response in calls:
        assert response.status_code == 401, response.text
        assert response.json()["code"] == "unauthorized"
    assert held(store) == before

    vote = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=good)
    assert vote.status_code == 200, vote.text
