import pathlib

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from backend.auth import Identity, InvalidToken
from backend.main import create_app
from backend.pipeline import Pipeline, ReadPost
from backend.settings import Settings

SPEC = yaml.safe_load(
    (pathlib.Path(__file__).parents[2] / "docs/api/openapi.yaml").read_text(encoding="utf-8")
)
REGISTRY = Registry().with_resource("urn:api", Resource(contents=SPEC, specification=DRAFT202012))

USERS = {
    "tok-alice": Identity("alice", "alice@example.com", True, True, "Alice", None),
    "tok-bob": Identity("bob", "bob@example.com", True, False),
    "tok-unverified": Identity("carol", "carol@example.com", False, False),
}


class FakeVerifier:
    def __init__(self):
        self.deleted = []

    def verify(self, token):
        if token not in USERS:
            raise InvalidToken(token)
        return USERS[token]

    def delete_user(self, uid):
        self.deleted.append(uid)


class ReadingStub:
    """Reads sample posts by status ID; anything else is private."""

    def read(self, url):
        from backend.pipeline import Unreadable

        if "/status/1845" in url:
            text = "From next month all city buses will be free on weekends."
            return ReadPost("x", "oembed", url, "sample_city_news", "2026-10-12T08:30:00Z", text)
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
        Settings(firebase_project_id="test"), verifier, pipeline=Pipeline(reader=ReadingStub())
    )
    return TestClient(app)


def auth(token):
    return {"Authorization": f"Bearer {token}"}
