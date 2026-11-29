"""Was this explanation helpful? (FR-CL-7) and Report a problem (FR-CL-8): table 4.2's two routes,
stored as table 4.3 and C.1 say, with the limits of 4.1.7."""

import hashlib
from dataclasses import asdict
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import FakeScheduler, FakeVerifier, ReadingStub, auth, make_store, still_clock

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"


def checked(client):
    return client.post("/checks", json={"url": BUSES}).json()["post_id"]


def record_of(client, post_id):
    return client.app.state.service.store.get_post(post_id)


def store_of(client):
    return client.app.state.service.store


@pytest.fixture
def study():
    """The study switch on (4.1.6)."""
    app = create_app(
        Settings(firebase_project_id="test", study=True),
        FakeVerifier(),
        store=make_store(),
        pipeline=Pipeline(reader=ReadingStub()),
        scheduler=FakeScheduler(),
        clock=still_clock(),
    )
    return TestClient(app)


# ------------------------------------------------------------------ feedback


def test_a_participants_answer_is_stored_by_participant_and_replaced_by_the_next(study):
    post_id = checked(study)
    url = f"/posts/{post_id}/feedback"
    headers = auth("tok-participant")
    assert study.post(url, json={"helpful": True}, headers=headers).status_code == 204
    first = store_of(study).get_feedback(post_id, "P07")
    assert first.helpful is True
    assert study.post(url, json={"helpful": False}, headers=headers).status_code == 204
    kept = store_of(study).get_feedback(post_id, "P07")
    assert (kept.post_id, kept.participant_id, kept.helpful) == (post_id, "P07", False)
    assert kept.updated_at >= first.updated_at
    # Never the account: the document holds no uid (table 4.3).
    assert set(asdict(kept)) == {"post_id", "participant_id", "helpful", "updated_at"}
    assert "dave" not in asdict(kept).values()
    assert study.get(f"/posts/{post_id}").json()["score"]["trust_index"] == 50


def test_without_a_participant_number_an_answer_is_204_and_nothing_is_written(study):
    post_id = checked(study)
    url = f"/posts/{post_id}/feedback"
    assert study.post(url, json={"helpful": True}).status_code == 204
    assert study.post(url, json={"helpful": True}, headers=auth("tok-alice")).status_code == 204
    store = store_of(study)
    assert store.get_feedback(post_id, "alice") is None
    if hasattr(store, "feedback"):
        assert store.feedback == {}


def test_with_the_study_switch_off_a_participants_answer_is_204_and_not_written(client):
    post_id = checked(client)
    url = f"/posts/{post_id}/feedback"
    response = client.post(url, json={"helpful": True}, headers=auth("tok-participant"))
    assert response.status_code == 204 and response.content == b""
    assert store_of(client).get_feedback(post_id, "P07") is None


def test_answers_are_limited_to_10_a_minute_per_account_and_unsigned_ones_are_not_counted(study):
    post_id = checked(study)
    url = f"/posts/{post_id}/feedback"
    unsigned = [study.post(url, json={"helpful": True}).status_code for _ in range(12)]
    assert unsigned == [204] * 12
    signed = [
        study.post(url, json={"helpful": True}, headers=auth("tok-participant")).status_code
        for _ in range(11)
    ]
    assert signed[:10] == [204] * 10 and signed[10] == 429
    other = study.post(url, json={"helpful": True}, headers=auth("tok-alice"))
    assert other.status_code == 204


# ------------------------------------------------------------------ reports


def test_a_report_is_kept_by_post_and_digest_and_a_repeat_raises_its_count(client):
    post_id = checked(client)
    url = f"/posts/{post_id}/reports"
    body = {"option": "broken_link", "note": "The fact-check link gives a 404."}
    assert client.post(url, json=body).status_code == 204
    assert client.post(url, json=body).status_code == 204
    assert client.post(url, json={"option": "other"}).status_code == 204
    store = store_of(client)
    kept = store.get_report(post_id, "broken_link", "The fact-check link gives a 404.")
    assert kept.count == 2
    other = store.get_report(post_id, "other", "")
    assert (other.count, other.note) == (1, "")
    # The expiry is 30 days after the first report, and no uid or IP is kept (tables 4.3, 4.4).
    created = datetime.fromisoformat(kept.created_at.replace("Z", "+00:00"))
    expires = datetime.fromisoformat(kept.expires_at.replace("Z", "+00:00"))
    assert expires - created == timedelta(days=30)
    assert set(asdict(kept)) == {"post_id", "option", "note", "count", "created_at", "expires_at"}
    assert client.get(f"/posts/{post_id}").json()["score"]["trust_index"] == 50


def test_a_repeated_report_does_not_move_its_expiry(client):
    post_id = checked(client)
    url = f"/posts/{post_id}/reports"
    client.post(url, json={"option": "different_claim"})
    first = store_of(client).get_report(post_id, "different_claim", "")
    client.post(url, json={"option": "different_claim"})
    again = store_of(client).get_report(post_id, "different_claim", "")
    assert (again.count, again.created_at, again.expires_at) == (
        2,
        first.created_at,
        first.expires_at,
    )


def test_the_report_key_is_the_post_and_the_sha256_of_option_and_note(client):
    post_id = checked(client)
    client.post(f"/posts/{post_id}/reports", json={"option": "other", "note": "Spam."})
    store = store_of(client)
    if hasattr(store, "reports"):
        digest = hashlib.sha256(b"other\nSpam.").hexdigest()
        assert list(store.reports) == [f"{post_id}__{digest}"]


def test_feedback_on_an_unknown_post_is_404_and_a_bad_body_400(client):
    assert (
        client.post("/posts/x%3A1/feedback", json={"helpful": True}).json()["code"] == "not_found"
    )
    assert (
        client.post("/posts/x%3A1/reports", json={"option": "broken_link"}).json()["code"]
        == "not_found"
    )
    post_id = checked(client)
    for path, body in (
        (f"/posts/{post_id}/feedback", {"helpful": "yes"}),
        (f"/posts/{post_id}/feedback", {}),
        (f"/posts/{post_id}/feedback", {"helpful": True, "participant": "P07"}),
        (f"/posts/{post_id}/reports", {"option": "spam"}),
        (f"/posts/{post_id}/reports", {"option": "link"}),
        (f"/posts/{post_id}/reports", {"option": "other", "note": "x" * 501}),
        (f"/posts/{post_id}/reports", {"option": "other", "extra": 1}),
        (f"/posts/{post_id}/reports", {"problem": "other"}),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 400 and response.json()["code"] == "invalid_request", body
    note = {"option": "other", "note": "x" * 500}
    assert client.post(f"/posts/{post_id}/reports", json=note).status_code == 204


def test_reports_are_limited_to_10_a_minute_per_ip(client):
    post_id = checked(client)
    headers = {"X-Forwarded-For": "203.0.113.9"}
    codes = [
        client.post(
            f"/posts/{post_id}/reports", json={"option": "other"}, headers=headers
        ).status_code
        for _ in range(11)
    ]
    assert codes[:10] == [204] * 10 and codes[10] == 429


def test_a_forged_forwarded_prefix_does_not_reset_the_limit(client):
    """4.3.3: the address Cloud Run appends last is the one counted, whatever the caller wrote
    before it."""
    post_id = checked(client)
    codes = [
        client.post(
            f"/posts/{post_id}/reports",
            json={"option": "other"},
            headers={"X-Forwarded-For": f"198.51.100.{i}, 203.0.113.77"},
        ).status_code
        for i in range(11)
    ]
    assert codes[:10] == [204] * 10 and codes[10] == 429


def test_a_result_has_its_reasons_with_its_score_and_fact_checks_were_searched(client):
    result = client.post("/checks", json={"url": BUSES}).json()["result"]
    assert "reasons_status" not in result and result["reasons"] is not None
    assert result["fact_check"]["searched"] is True
    assert result["fact_check"]["last_searched_at"] is not None
