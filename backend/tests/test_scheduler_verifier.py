"""The verifier of Cloud Scheduler's OIDC token on the internal routes (NFR-SC-5, system design
4.1.3, 4.1.7, table 4.12, and the test beside the table in 4.3.3: a token with the right audience
from another service account is 401 at the application layer).

GoogleOidcVerifier hands the token to google-auth's `verify_oauth2_token`, which checks Google's
signature, the issuer, the expiry and the audience, and then checks itself that the token is the
scheduler's service account with a verified email. The library's check is replaced here by one
that knows a few tokens and refuses another audience as the library does; what is tested is the
verifier's use of it and its own check of the account, then the three routes with the verifier
the service builds from its settings.
"""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from backend.api.verifier import GoogleOidcVerifier, InvalidToken
from backend.main import create_app
from backend.pipeline.pipeline import Pipeline

from .conftest import auth, make_store, schema_errors
from .test_robustness import STEADY, FakeFactChecks, FakeGate, FakeMachine, FakeReader
from .whole_store import held

AUDIENCE = "https://crowdtrust-internal.example.run.app"
SCHEDULER = "scheduler@crowdtrust-test.iam.gserviceaccount.com"
INTERNAL = ("/internal/recheck", "/internal/chain/batch", "/internal/chain/daily")


def claims(audience=AUDIENCE, email=SCHEDULER, verified=True) -> dict:
    return {
        "iss": "https://accounts.google.com",
        "aud": audience,
        "email": email,
        "email_verified": verified,
    }


# The tokens the stand-in knows, by the case each one is.
TOKENS = {
    "the-schedulers-token": claims(),
    "another-audiences-token": claims(audience="https://elsewhere.example.run.app"),
    "another-accounts-token": claims(email="intruder@crowdtrust-test.iam.gserviceaccount.com"),
    "an-unverified-email-token": claims(verified=False),
}
REFUSED = ("another-audiences-token", "another-accounts-token", "an-unverified-email-token")


class GoogleCheck:
    """Stands in for google.oauth2.id_token.verify_oauth2_token: a token it does not know has a
    bad signature, and one for another audience is refused, both with ValueError as the library
    raises them. It records the audiences it was asked for."""

    def __init__(self):
        self.audiences = []

    def verify_oauth2_token(self, token, request, audience=None):
        self.audiences.append(audience)
        if token not in TOKENS:
            raise ValueError("Could not verify token signature.")
        found = TOKENS[token]
        if found["aud"] != audience:
            raise ValueError(f"Token has wrong audience {found['aud']}")
        return dict(found)


@pytest.fixture
def google(monkeypatch):
    check = GoogleCheck()
    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token", check.verify_oauth2_token)
    return check


def test_only_the_schedulers_account_with_a_verified_email_passes(google):
    verifier = GoogleOidcVerifier(AUDIENCE, SCHEDULER)
    verifier.verify("the-schedulers-token")
    for token in (*REFUSED, "a-token-signed-by-someone-else"):
        with pytest.raises(InvalidToken):
            verifier.verify(token)
    assert set(google.audiences) == {AUDIENCE}


@pytest.fixture
def internal(google):
    """The internal service, which builds its GoogleOidcVerifier from the settings (C.2)."""
    settings = replace(
        STEADY,
        service_role="internal",
        scheduler_audience=AUDIENCE,
        scheduler_service_account=SCHEDULER,
    )
    pipeline = Pipeline(
        reader=FakeReader(), gate=FakeGate(), fact_checks=FakeFactChecks(), machine=FakeMachine()
    )
    app = create_app(settings, store=make_store(), pipeline=pipeline)
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.threat("internal_routes")
def test_the_internal_routes_refuse_every_token_but_the_schedulers_and_write_nothing(internal):
    store = internal.app.state.service.store
    before = held(store)
    for path in INTERNAL:
        refused = [internal.post(path)] + [internal.post(path, headers=auth(t)) for t in REFUSED]
        for response in refused:
            assert response.status_code == 401, (path, response.text)
            assert response.json()["code"] == "unauthorized"
            assert schema_errors("Error", response.json()) == []
    assert held(store) == before
    for path in INTERNAL:
        response = internal.post(path, headers=auth("the-schedulers-token"))
        assert response.status_code == 200, (path, response.text)
        assert schema_errors("RunSummary", response.json()) == []
