"""Accounts of the Authentication emulator through the real verifier (system design 4.3.1: CI
adds the Firebase emulators, and the Authentication emulator gives test accounts whose email can
be verified; NFR-SC-1, FR-VT-1).

An account is made through the emulator as a client would make one, its ID token is taken as the
client takes it, and the API is called with it through FirebaseVerifier, unchanged: GET /me and a
vote. An account whose email is verified votes; one whose email is not is refused with 403 and
the store keeps what it held.

What these tokens prove, and what they do not: the emulator issues tokens with the claims
Firebase Authentication writes (the issuer and audience of the project, the account's id, its
email and whether that email is verified), and the verifier reads them as it reads the real ones.
They are not signed, and with the emulator's address set the library does not check a signature,
a key id or the algorithm; that check is tested with tokens signed in the test
(test_firebase_tokens.py).

Skipped unless the emulator runs (`firebase emulators:exec --only firestore,auth`, which sets
FIREBASE_AUTH_EMULATOR_HOST); the test never starts one.
"""

import os
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api.verifier import FirebaseVerifier
from backend.main import create_app
from backend.pipeline.pipeline import Pipeline

from .conftest import auth, make_store
from .signed_tokens import GoogleKeys, forget_firebase_app
from .test_robustness import STEADY, FakeFactChecks, FakeGate, FakeMachine, FakeReader
from .whole_store import held

pytestmark = pytest.mark.skipif(
    not os.environ.get("FIREBASE_AUTH_EMULATOR_HOST"),
    reason="needs the Authentication emulator",
)

PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "demo-crowdtrust")
# The emulator takes any API key; a client sends its project's, which names the project only.
API_KEY = "emulator"
# The emulator's administrator's bypass, which only the test uses, to mark an email verified.
OWNER = {"Authorization": "Bearer owner"}


def identity_url(path: str) -> str:
    host = os.environ["FIREBASE_AUTH_EMULATOR_HOST"]
    return f"http://{host}/identitytoolkit.googleapis.com/v1/{path}"


class Accounts:
    """The emulator's accounts made by one test, and their deletion afterwards."""

    def __init__(self, http: httpx.Client):
        self.http = http
        self.made: list[str] = []

    def make(self, verified: bool) -> str:
        """A new account with an email, verified or not, and the ID token a client signed in to
        it holds."""
        email = f"user-{uuid.uuid4().hex[:10]}@example.com"
        passphrase = f"pp-{uuid.uuid4().hex}"
        if verified:
            path = f"projects/{PROJECT}/accounts"
            body = {"email": email, "password": passphrase, "emailVerified": True}
            made = self.http.post(identity_url(path), json=body, headers=OWNER)
        else:
            body = {"email": email, "password": passphrase}
            made = self.http.post(identity_url(f"accounts:signUp?key={API_KEY}"), json=body)
        assert made.status_code == 200, made.text
        self.made.append(made.json()["localId"])
        signed_in = self.http.post(
            identity_url(f"accounts:signInWithPassword?key={API_KEY}"),
            json={"email": email, "password": passphrase, "returnSecureToken": True},
        )
        assert signed_in.status_code == 200, signed_in.text
        return signed_in.json()["idToken"]

    def delete_all(self) -> None:
        for uid in self.made:
            path = f"projects/{PROJECT}/accounts:delete"
            self.http.post(identity_url(path), json={"localId": uid}, headers=OWNER)


@pytest.fixture
def accounts(monkeypatch):
    """The emulator's accounts; any connection off the machine is refused and fails the test."""
    keys = GoogleKeys({})
    keys.install(monkeypatch)
    forget_firebase_app()
    with httpx.Client(timeout=10.0) as http:
        made = Accounts(http)
        yield made
        made.delete_all()
    forget_firebase_app()
    assert keys.stray == [], "a test reached an address outside the machine"


@pytest.fixture
def client(accounts):
    """The app with the real FirebaseVerifier for the emulator's project."""
    pipeline = Pipeline(
        reader=FakeReader(), gate=FakeGate(), fact_checks=FakeFactChecks(), machine=FakeMachine()
    )
    app = create_app(STEADY, FirebaseVerifier(PROJECT), store=make_store(), pipeline=pipeline)
    return TestClient(app, raise_server_exceptions=False)


def consent(client, token: str) -> None:
    version = client.app.state.service.settings.privacy_notice_version
    response = client.post("/me/consent", json={"version": version}, headers=auth(token))
    assert response.status_code == 204, response.text


def a_post(client) -> str:
    response = client.post("/checks", json={"text": "City buses are free on weekends."})
    assert response.status_code == 200, response.text
    return response.json()["post_id"]


def test_an_emulator_account_with_a_verified_email_reads_me_and_votes(client, accounts):
    token = accounts.make(verified=True)
    me = client.get("/me", headers=auth(token))
    assert me.status_code == 200, me.text
    assert me.json()["uid"] == accounts.made[-1] and me.json()["email_verified"] is True
    consent(client, token)
    post_id = a_post(client)
    vote = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth(token))
    assert vote.status_code == 200, vote.text
    assert client.app.state.service.store.get_post(post_id).real_votes == 1


@pytest.mark.threat("coordinated_voting")
def test_an_emulator_account_whose_email_is_not_verified_cannot_vote(client, accounts):
    token = accounts.make(verified=False)
    me = client.get("/me", headers=auth(token))
    assert me.status_code == 200, me.text
    assert me.json()["uid"] == accounts.made[-1] and me.json()["email_verified"] is False
    consent(client, token)
    post_id = a_post(client)
    store = client.app.state.service.store
    before = held(store)
    vote = client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth(token))
    assert vote.status_code == 403, vote.text
    assert vote.json()["code"] == "email_not_verified"
    # The refusal writes nothing but the account's count against its vote limit, which every
    # vote request makes before the service is called (FR-VT-4, 4.1.7).
    after = held(store)
    counted = after["rate_limits"].pop(f"votes__{accounts.made[-1]}")
    assert counted["minute_count"] == 1
    assert after == before
