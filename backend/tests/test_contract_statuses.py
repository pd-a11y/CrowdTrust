"""Every status the service sends on an operation is one the contract lists for it (4.1.1, rule
two; 4.1.3; table B-2). Version 1.10 of the contract added the statuses the service already sent
and the operations' entries did not list; each case below sends one request that gets one of them
and checks the answer is the contract's Error object:

- 400 invalid_request, a parameter outside the contract (4.1.3);
- 401 unauthorized, a token that is sent and not valid where the token is optional (table B-2);
- 503 service_unavailable with retry_after, the service in maintenance (4.2.5).

The two answers that belong to no operation, a path the service does not serve and a method a
path does not have, are the contract's Conventions; the last test sends both, on each service."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from backend.api import errors
from backend.main import create_app

from .conftest import SPEC, FakeScheduler, FakeVerifier, auth, make_store, schema_errors
from .test_robustness import BUSES, SCHED, STEADY, make

ALICE = auth("tok-alice")
NOT_VALID = auth("tok-nobody")
POST = "x:1845"
NOTICE = STEADY.privacy_notice_version

# (operation as the contract names it, status, method, path, body, headers): the request of each
# status an operation gained in version 1.10. The 503 cases are sent in maintenance mode.
ADDED = [
    ("POST /checks", 401, "POST", "/checks", {"url": BUSES}, NOT_VALID),
    ("GET /checks/{check_id}", 401, "GET", "/checks/check-1", None, NOT_VALID),
    ("GET /checks/{check_id}", 503, "GET", "/checks/check-1", None, {}),
    ("GET /posts/{post_id}", 400, "GET", "/posts/abc", None, {}),
    ("GET /posts/{post_id}", 401, "GET", f"/posts/{POST}", None, NOT_VALID),
    ("GET /posts/{post_id}", 503, "GET", f"/posts/{POST}", None, {}),
    ("GET /posts/{post_id}/history", 400, "GET", "/posts/abc/history", None, {}),
    ("GET /posts/{post_id}/history", 503, "GET", f"/posts/{POST}/history", None, {}),
    ("POST /posts/{post_id}/vote", 503, "POST", f"/posts/{POST}/vote", {"vote": "real"}, ALICE),
    (
        "POST /posts/{post_id}/feedback",
        401,
        "POST",
        f"/posts/{POST}/feedback",
        {"helpful": True},
        NOT_VALID,
    ),
    (
        "POST /posts/{post_id}/feedback",
        503,
        "POST",
        f"/posts/{POST}/feedback",
        {"helpful": True},
        {},
    ),
    (
        "POST /posts/{post_id}/reports",
        401,
        "POST",
        f"/posts/{POST}/reports",
        {"option": "other"},
        NOT_VALID,
    ),
    (
        "POST /posts/{post_id}/reports",
        503,
        "POST",
        f"/posts/{POST}/reports",
        {"option": "other"},
        {},
    ),
    ("GET /posts/{post_id}/explanation", 400, "GET", "/posts/abc/explanation", None, {}),
    ("GET /needs-votes", 400, "GET", "/needs-votes?limit=51", None, ALICE),
    ("GET /needs-votes", 503, "GET", "/needs-votes", None, ALICE),
    ("GET /me", 503, "GET", "/me", None, ALICE),
    ("POST /me/consent", 503, "POST", "/me/consent", {"version": NOTICE}, ALICE),
    ("GET /me/votes", 503, "GET", "/me/votes", None, ALICE),
    ("GET /audit/{day}", 400, "GET", "/audit/2026-1-1", None, {}),
    ("GET /audit/{day}", 503, "GET", "/audit/2026-10-11", None, {}),
    ("POST /internal/chain/daily", 400, "POST", "/internal/chain/daily?day=abc", None, SCHED),
]

# The code of each status above (table B-2).
CODE = {400: "invalid_request", 401: "unauthorized", 503: "service_unavailable"}


def listed(operation: str) -> set[int]:
    """The statuses the contract lists for an operation, "METHOD /path"."""
    method, path = operation.split(" ", 1)
    return {int(status) for status in SPEC["paths"][path][method.lower()]["responses"]}


def client_for(status: int):
    """The service as the tests make it on STEADY, in maintenance for a 503."""
    if status == 503:
        return make(replace(STEADY, maintenance_mode=True))[0]
    return make(STEADY)[0]


@pytest.mark.parametrize(
    ("operation", "status", "method", "path", "body", "headers"),
    ADDED,
    ids=[f"{row[0]} {row[1]}" for row in ADDED],
)
def test_each_added_status_is_sent_listed_and_the_error_object(
    operation, status, method, path, body, headers
):
    assert status in listed(operation)
    response = client_for(status).request(method, path, json=body, headers=headers)
    assert response.status_code == status, response.text
    error = response.json()
    assert schema_errors("Error", error) == []
    assert error["code"] == CODE[status]
    assert errors.STATUS[error["code"]] == status
    if status == 503:
        # Table 4.9: an answer that asks the client to wait says how long, in both places.
        assert error["retry_after"] >= 1
        assert response.headers["Retry-After"] == str(error["retry_after"])


def test_each_added_status_has_one_case():
    """No (operation, status) twice in the table."""
    pairs = [(row[0], row[1]) for row in ADDED]
    assert len(pairs) == len(set(pairs))


@pytest.mark.parametrize(
    ("role", "method", "path", "status", "code"),
    [
        ("public", "GET", "/no-such-path", 404, "not_found"),
        ("public", "POST", "/internal/recheck", 404, "not_found"),
        ("internal", "GET", "/me", 404, "not_found"),
        ("public", "GET", "/me/", 404, "not_found"),
        ("public", "POST", "/checks/", 404, "not_found"),
        ("internal", "POST", "/internal/recheck/", 404, "not_found"),
        ("public", "PUT", "/health", 400, "invalid_request"),
        ("internal", "PUT", "/internal/recheck", 400, "invalid_request"),
    ],
)
def test_the_answers_of_no_operation_are_the_conventions(role, method, path, status, code):
    """A path the service does not serve is 404 not_found: the other service's (C.2), and a served
    path with a slash added, which is not redirected (4.1.3: an answer outside 2xx is the Error
    object). A method a path does not have is 400 invalid_request (table B-2)."""
    settings = replace(STEADY, service_role=role)
    app = create_app(settings, FakeVerifier(), store=make_store(), scheduler=FakeScheduler())
    response = TestClient(app).request(method, path, headers=SCHED)
    assert response.status_code == status, response.text
    assert schema_errors("Error", response.json()) == []
    assert response.json()["code"] == code
