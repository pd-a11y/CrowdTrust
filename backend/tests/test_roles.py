"""SERVICE_ROLE decides which routes a process mounts (C.2, figure 4.2): the public service has only
the public paths, the internal service only the three internal routes, the other side's paths
answer 404, and /health answers on both."""

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import (
    FakeScheduler,
    FakeVerifier,
    ReadingStub,
    agree,
    auth,
    make_store,
    schema_errors,
    still_clock,
)

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
SCHED = {"Authorization": "Bearer sched-ok"}
INTERNAL = ("/internal/recheck", "/internal/chain/batch", "/internal/chain/daily")


def app_for(role, verifier=None, scheduler=None):
    return create_app(
        Settings(firebase_project_id="test", service_role=role),
        verifier,
        store=make_store(),
        pipeline=Pipeline(reader=ReadingStub()),
        scheduler=scheduler,
        clock=still_clock(),
    )


def paths(app):
    return {r.path for r in app.routes if isinstance(r, APIRoute)}


def assert_not_found(response):
    assert response.status_code == 404, response.text
    assert response.json()["code"] == "not_found"
    assert schema_errors("Error", response.json()) == []


@pytest.mark.threat("internal_routes")
def test_the_public_service_has_no_internal_route():
    """The public service is built without the scheduler's verifier: it has nothing to guard."""
    client = agree(TestClient(app_for("public", verifier=FakeVerifier())))
    for path in INTERNAL:
        assert_not_found(client.post(path, headers=SCHED))
    check = client.post("/checks", json={"url": BUSES})
    assert check.status_code == 200, check.text
    assert client.get(f"/posts/{check.json()['post_id']}").status_code == 200
    assert client.get("/me", headers=auth("tok-alice")).status_code == 200
    assert client.get("/health").status_code == 200


def test_the_internal_service_has_only_the_three_internal_routes():
    """The internal service is built without the Firebase verifier: no public route needs it."""
    app = app_for("internal", scheduler=FakeScheduler())
    assert paths(app) == set(INTERNAL) | {"/health"}
    client = TestClient(app)
    assert_not_found(client.post("/checks", json={"url": BUSES}))
    assert_not_found(client.get("/posts/x:1845"))
    assert_not_found(client.get("/me", headers=auth("tok-alice")))
    for path in INTERNAL:
        assert client.post(path).status_code == 401, path
        response = client.post(path, headers=SCHED)
        assert response.status_code == 200, path
        assert schema_errors("RunSummary", response.json()) == []
    assert client.get("/health").status_code == 200


def test_unset_mounts_both_sets(monkeypatch):
    monkeypatch.delenv("SERVICE_ROLE", raising=False)
    assert Settings().service_role == "all"
    app = create_app(verifier=FakeVerifier(), scheduler=FakeScheduler())
    assert set(INTERNAL) | {"/checks", "/me", "/health"} <= paths(app)


def test_the_role_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("SERVICE_ROLE", "internal")
    settings = Settings()
    assert settings.service_role == "internal"
    assert settings.serves_internal and not settings.serves_public


@pytest.mark.parametrize("role", ["jobs", "PUBLIC", "public,internal"])
def test_a_wrong_role_stops_the_start(monkeypatch, role):
    monkeypatch.setenv("SERVICE_ROLE", role)
    with pytest.raises(ValueError, match="public, internal or all"):
        Settings()
    with pytest.raises(ValueError, match="SERVICE_ROLE"):
        Settings(service_role=role)
