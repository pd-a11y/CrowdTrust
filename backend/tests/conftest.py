import os
import pathlib
import uuid
from datetime import UTC, datetime

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from backend.adapters.memory_store import MemoryStore
from backend.api.verifier import InvalidToken
from backend.main import create_app
from backend.pipeline.interfaces import ReadPost
from backend.pipeline.pipeline import Pipeline
from backend.service.identity import Identity
from backend.settings import Settings

SPEC = yaml.safe_load(
    (pathlib.Path(__file__).parents[2] / "docs/api/openapi.yaml").read_text(encoding="utf-8")
)
REGISTRY = Registry().with_resource("urn:api", Resource(contents=SPEC, specification=DRAFT202012))

USERS = {
    "tok-alice": Identity("alice", "alice@example.com", True, True, "Alice", None),
    "tok-bob": Identity("bob", "bob@example.com", True, False),
    "tok-unverified": Identity("carol", "carol@example.com", False, False),
    # A user-test account: its token carries the participant number (4.1.7).
    "tok-participant": Identity("dave", "dave@example.com", True, False, participant="P07"),
}


def make_store():
    """MemoryStore, or FirestoreStore on the emulator when CROWDTRUST_TEST_STORE=firestore.

    Each store gets its own collection prefix, so tests do not see each other's documents. The
    emulator is started by `firebase emulators:exec`, which sets FIRESTORE_EMULATOR_HOST.
    """
    if os.environ.get("CROWDTRUST_TEST_STORE") != "firestore":
        return MemoryStore()
    if not os.environ.get("FIRESTORE_EMULATOR_HOST"):
        raise RuntimeError(
            "CROWDTRUST_TEST_STORE=firestore needs the Firestore emulator (firebase emulators:exec)"
        )
    from backend.adapters.firestore_store import FirestoreStore

    project = os.environ.get("GOOGLE_CLOUD_PROJECT", "demo-crowdtrust")
    return FirestoreStore(
        project=project,
        prefix=f"t{uuid.uuid4().hex[:10]}_",
        timeout_s=Settings().store_timeout_s,
    )


def still_clock():
    """The service's clock, stopped at the moment the app is made. The rate limits count by the
    clock minute (4.1.7): a test that counts requests against them must not see a new minute
    start halfway through. Tests that need time to pass move a clock of their own."""
    moment = datetime.now(UTC)
    return lambda: moment


def count_documents(store, collection: str) -> int:
    """How many documents a collection holds, in either store (the service never needs to ask)."""
    if isinstance(store, MemoryStore):
        return len(getattr(store, collection))
    return len(list(store._col(collection).stream()))


class FakeVerifier:
    def __init__(self):
        self.deleted = []

    def verify(self, token):
        if token not in USERS:
            raise InvalidToken(token)
        return USERS[token]

    def delete_user(self, uid):
        self.deleted.append(uid)


class FakeScheduler:
    """Cloud Scheduler's OIDC token, as the tests present it."""

    def verify(self, token):
        if token != "sched-ok":
            raise InvalidToken(token)


class ReadingStub:
    """Reads sample posts by status ID; status 998 is X not answering (unavailable); anything
    else is private."""

    def read(self, url):
        from backend.pipeline.interfaces import Unreadable

        if "/status/1845" in url:
            text = "From next month all city buses will be free on weekends."
            return ReadPost("x", "oembed", url, "sample_city_news", "2026-10-12T08:30:00Z", text)
        if "/status/998" in url:
            raise RuntimeError("X answered 503")
        raise Unreadable("private")


def schema_errors(name, value):
    validator = Draft202012Validator(
        {"$ref": f"urn:api#/components/schemas/{name}"},
        registry=REGISTRY,
        format_checker=FormatChecker(),
    )
    return [f"{list(e.path)}: {e.message}" for e in validator.iter_errors(value)]


@pytest.fixture
def verifier():
    return FakeVerifier()


@pytest.fixture
def client(verifier):
    app = create_app(
        Settings(firebase_project_id="test"),
        verifier,
        store=make_store(),
        pipeline=Pipeline(reader=ReadingStub()),
        scheduler=FakeScheduler(),
        clock=still_clock(),
    )
    return agree(TestClient(app))


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def agree(client, tokens=tuple(USERS)):
    """The signed-in callers of a test have agreed to the privacy notice, as a client records it
    right after sign-in (POST /me/consent, 4.1.7); returns the client."""
    version = client.app.state.service.settings.privacy_notice_version
    for token in tokens:
        response = client.post("/me/consent", json={"version": version}, headers=auth(token))
        assert response.status_code == 204, response.text
    return client


def settled(client, tokens=tuple(USERS)):
    """The callers' accounts have had four votes settled, two right and two wrong (r = s = 2):
    their reputation is 0.5, as a new account's, but two right votes have raised the limit to 0.6,
    so a vote weighs 0.5, not the new-account cap (FR-VT-3). Call after `agree`, which makes the
    records; returns the client."""
    store = client.app.state.service.store
    for token in tokens:
        user = store.get_user(USERS[token].uid)
        user.r, user.s = 2, 2
        store.put_user(user)
    return client
