from datetime import UTC, datetime

from fastapi.routing import APIRoute

from backend.main import create_app
from backend.service import day_of

from .conftest import SPEC, FakeVerifier, auth, schema_errors

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"


def test_routes_are_the_paths_of_the_spec():
    spec = {(method.upper(), path) for path, item in SPEC["paths"].items() for method in item}
    app = create_app(verifier=FakeVerifier())
    routes = {(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in r.methods}
    assert routes == spec


def test_every_response_matches_its_schema(client):
    check = client.post("/checks", json={"url": BUSES})
    assert check.status_code == 200
    assert schema_errors("Check", check.json()) == []
    post_id = check.json()["post_id"]
    pasted = client.post(
        "/checks", json={"text": "Buses are free from Monday."}, headers=auth("tok-bob")
    )
    assert schema_errors("Check", pasted.json()) == []

    responses = {
        "Result": client.get(f"/posts/{post_id}", headers=auth("tok-alice")),
        "History": client.get(f"/posts/{post_id}/history"),
        "VoteResult": client.post(
            f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice")
        ),
        "User": client.get("/me", headers=auth("tok-alice")),
        "VoteList": client.get("/me/votes", headers=auth("tok-alice")),
        "NeedsVotesList": client.get("/needs-votes", headers=auth("tok-alice")),
    }
    for name, response in responses.items():
        assert response.status_code == 200, (name, response.text)
        assert schema_errors(name, response.json()) == [], name
    assert (
        schema_errors("Result", client.get(f"/posts/{post_id}", headers=auth("tok-alice")).json())
        == []
    )
    assert schema_errors("Check", client.get(f"/checks/{check.json()['check_id']}").json()) == []
    assert schema_errors("Health", client.get("/healthz").json()) == []
    today = day_of(datetime.now(UTC))
    scheduler = {"Authorization": "Bearer sched-ok"}
    daily = client.post(f"/internal/chain/daily?day={today}", headers=scheduler)
    assert daily.status_code == 200 and schema_errors("RunSummary", daily.json()) == []
    audit = client.get(f"/audit/{today}")
    assert audit.status_code == 200, audit.text
    assert schema_errors("AuditDay", audit.json()) == []


def test_errors_match_the_error_schema(client):
    for response in (
        client.post("/checks", json={"url": BUSES, "text": "both"}),
        client.post("/checks", json={"url": "https://x.com/a/status/99"}),
        client.get("/posts/x%3A1"),
        client.post("/posts/x%3A1/vote", json={"vote": "real"}),
        client.get("/nowhere"),
        client.get("/audit/yesterday"),
        client.get("/audit/2026-01-01"),
    ):
        assert schema_errors("Error", response.json()) == [], response.text
