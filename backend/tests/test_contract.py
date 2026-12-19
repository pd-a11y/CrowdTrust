from dataclasses import replace
from datetime import UTC, datetime, timedelta

from fastapi.routing import APIRoute

from backend.main import create_app
from backend.times import day_of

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
    assert schema_errors("Health", client.get("/health").json()) == []
    agreed = client.post("/me/consent", json={"version": "1"}, headers=auth("tok-bob"))
    assert agreed.status_code == 204 and agreed.content == b""
    assert client.get("/me", headers=auth("tok-bob")).json()["privacy_notice_version"] == "1"
    explanation = client.get(f"/posts/{post_id}/explanation")
    assert explanation.status_code == 200, explanation.text
    assert schema_errors("Explanation", explanation.json()) == []
    score = client.get(f"/posts/{post_id}").json()["score"]
    assert score["blended_band"] == "uncertain" and score["params_version"] == "params-0"
    entries = responses["History"].json()["entries"]
    assert [(e["cause"], e["params_version"]) for e in entries] == [("first_check", "params-0")]
    # Only a day that has ended is anchored (4.2.2): a closed entry of yesterday's, so that the
    # daily run has a day to anchor.
    yesterday = day_of(datetime.now(UTC) - timedelta(days=1))
    store = client.app.state.service.store
    store.append_history(replace(store.get_entry(post_id, 1), post_id="x:1", day=yesterday))
    scheduler = {"Authorization": "Bearer sched-ok"}
    daily = client.post(f"/internal/chain/daily?day={yesterday}", headers=scheduler)
    assert daily.status_code == 200 and schema_errors("RunSummary", daily.json()) == []
    audit = client.get(f"/audit/{yesterday}")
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
        client.get("/posts/x%3A1/explanation"),
        client.post("/posts/x%3A1/feedback", json={"helpful": True}),
        client.post("/posts/x%3A1/reports", json={"option": "other", "note": "x" * 501}),
        client.put("/checks", json={"url": BUSES}),
        client.delete("/posts/x%3A1"),
        client.post("/me/consent", json={"version": "0"}, headers=auth("tok-alice")),
        client.post("/me/consent", json={"version": "1"}),
    ):
        assert schema_errors("Error", response.json()) == [], response.text


def test_a_method_a_path_does_not_have_is_400_invalid_request_with_the_error_schema(client):
    """4.1.3: every non-2xx answer is the Error object; a request outside the contract is
    invalid_request (table B-2), never Starlette's {"detail": ...}."""
    for response in (client.put("/checks", json={}), client.post("/me"), client.get("/checks")):
        assert response.status_code == 400, response.text
        assert response.json()["code"] == "invalid_request"
        assert "detail" not in response.json()
        assert schema_errors("Error", response.json()) == []


def test_the_contract_version_is_the_apps():
    assert create_app(verifier=FakeVerifier()).version == SPEC["info"]["version"] == "1.15.0"


def test_a_preflight_asking_for_x_client_version_is_allowed():
    """4.1.3: the clients send X-Client-Version; the browser asks first."""
    from fastapi.testclient import TestClient

    from backend.settings import Settings

    origin = "https://crowdtrust.example"
    app = create_app(Settings(allowed_origins=[origin]), verifier=FakeVerifier())
    response = TestClient(app).options(
        "/checks",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-client-version",
        },
    )
    assert response.status_code == 200, response.text
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "x-client-version" in allowed


def test_a_preflight_asking_for_x_client_recognition_failures_is_allowed():
    """Table 4.10: the clients report the posts they failed to recognise in a header; the browser
    asks first."""
    from fastapi.testclient import TestClient

    from backend.settings import Settings

    origin = "https://crowdtrust.example"
    app = create_app(Settings(allowed_origins=[origin]), verifier=FakeVerifier())
    response = TestClient(app).options(
        "/posts/x:1",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "x-client-version,x-client-recognition-failures",
        },
    )
    assert response.status_code == 200, response.text
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "x-client-recognition-failures" in allowed


def test_an_origin_that_is_not_listed_gets_no_cors_header():
    """4.1.7 and table 4.12: only the listed origins may read the API from a browser. A preflight
    and a plain request from any other origin, or from the opaque origin null, carry no
    access-control-allow-origin header; the listed origin's do."""
    from fastapi.testclient import TestClient

    from backend.settings import Settings

    listed = "https://crowdtrust.example"
    app = create_app(Settings(allowed_origins=[listed]), verifier=FakeVerifier())
    client = TestClient(app)

    def preflight(origin):
        return client.options(
            "/checks", headers={"Origin": origin, "Access-Control-Request-Method": "POST"}
        )

    assert preflight(listed).headers["access-control-allow-origin"] == listed
    plain = client.get("/health", headers={"Origin": listed})
    assert plain.headers["access-control-allow-origin"] == listed
    for origin in ("https://unlisted.example", "null", "https://crowdtrust.example.evil.test"):
        assert "access-control-allow-origin" not in preflight(origin).headers, origin
        plain = client.get("/health", headers={"Origin": origin})
        assert plain.status_code == 200 and "access-control-allow-origin" not in plain.headers


def test_every_operation_that_takes_the_clients_version_takes_its_recognition_failures():
    parameters = SPEC["components"]["parameters"]
    report = parameters["ClientRecognitionFailures"]
    assert report["name"] == "X-Client-Recognition-Failures"
    assert report["in"] == "header" and report["required"] is False
    assert report["schema"] == {"type": "integer", "minimum": 1, "maximum": 99}
    version = "#/components/parameters/ClientVersion"
    failures = "#/components/parameters/ClientRecognitionFailures"
    operations = [op for item in SPEC["paths"].values() for op in item.values()]
    with_version = [op for op in operations if {"$ref": version} in op.get("parameters", [])]
    assert with_version
    for op in operations:
        refs = op.get("parameters", [])
        assert ({"$ref": failures} in refs) == ({"$ref": version} in refs), op["operationId"]
