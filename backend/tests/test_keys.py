"""The four keys of 4.1.7 (figure 4.4's Keys): never in a repr, and no development HMAC key where
the deployment's store is used (4.1.8)."""

import pytest
from fastapi.testclient import TestClient

from backend.adapters.keys import Keys
from backend.adapters.memory_store import MemoryStore
from backend.main import DEVELOPMENT_HMAC_KEY, create_app, keys_for
from backend.pipeline.audit import post_key
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import FakeScheduler, FakeVerifier, ReadingStub

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
SAMPLE = "a sample value"


def test_no_key_reaches_a_repr():
    keys = Keys(hmac_key=SAMPLE, signing_key=SAMPLE, rpc_url=SAMPLE, fact_check_api_key=SAMPLE)
    assert SAMPLE not in repr(keys) and SAMPLE not in str(keys)


def test_the_environment_variables_are_the_way_in(monkeypatch):
    """4.1.9: Cloud Run fills them from Secret Manager when a revision starts."""
    monkeypatch.setenv("AUDIT_HMAC_KEY", "h")
    monkeypatch.setenv("CHAIN_PRIVATE_KEY", "s")
    monkeypatch.setenv("CHAIN_RPC_URL", "r")
    monkeypatch.setenv("FACTCHECK_API_KEY", "f")
    assert Keys.from_environment() == Keys("h", "s", "r", "f")


def test_with_firestore_an_empty_hmac_key_stops_the_start():
    settings = Settings(firebase_project_id="test", store="firestore")
    with pytest.raises(ValueError, match="AUDIT_HMAC_KEY"):
        keys_for(settings, Keys())
    with pytest.raises(ValueError, match="AUDIT_HMAC_KEY"):
        create_app(settings, FakeVerifier(), store=MemoryStore(), keys=Keys())
    assert keys_for(settings, Keys(hmac_key="k")).hmac_key == "k"


def app_with(keys, settings=None):
    return create_app(
        settings or Settings(firebase_project_id="test"),
        FakeVerifier(),
        store=MemoryStore(),
        pipeline=Pipeline(reader=ReadingStub()),
        scheduler=FakeScheduler(),
        keys=keys,
    )


def test_with_the_memory_store_an_empty_key_is_the_development_key():
    """A laptop and the tests get stable pseudonyms, under the key they always had."""
    assert keys_for(Settings(store="memory"), Keys()).hmac_key == DEVELOPMENT_HMAC_KEY
    app = app_with(Keys())
    recorder = app.state.service.recorder
    assert recorder.hmac_key == DEVELOPMENT_HMAC_KEY == "crowdtrust-development-key"
    assert recorder.post_key("x:1", "ab" * 32) == post_key(
        "crowdtrust-development-key", "x:1", "ab" * 32
    )


def test_the_key_given_is_the_key_used():
    client = TestClient(app_with(Keys(hmac_key="given")))
    assert client.post("/checks", json={"url": BUSES}).status_code == 200
    recorder = client.app.state.service.recorder
    assert recorder.hmac_key == "given"
    assert recorder.post_key("x:1", "ab" * 32) == post_key("given", "x:1", "ab" * 32)
