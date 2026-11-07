from .conftest import auth

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"


def checked(client):
    return client.post("/checks", json={"url": BUSES}).json()["post_id"]


def record_of(client, post_id):
    return client.app.state.service.store.get_post(post_id)


def test_helpful_answers_are_counted_per_post_without_who_gave_them(client):
    post_id = checked(client)
    assert client.post(f"/posts/{post_id}/helpful", json={"helpful": True}).status_code == 204
    signed = client.post(
        f"/posts/{post_id}/helpful", json={"helpful": False}, headers=auth("tok-alice")
    )
    assert signed.status_code == 204
    assert record_of(client, post_id).helpful == {"helpful": 1, "not_helpful": 1}
    assert client.get(f"/posts/{post_id}").json()["score"]["trust_index"] == 50


def test_a_report_is_kept_with_the_post_and_never_changes_the_score(client):
    post_id = checked(client)
    body = {"problem": "link", "details": "The fact-check link gives a 404."}
    assert client.post(f"/posts/{post_id}/report", json=body).status_code == 204
    assert client.post(f"/posts/{post_id}/report", json={"problem": "other"}).status_code == 204
    reports = record_of(client, post_id).reports
    assert [(r["problem"], r["details"]) for r in reports] == [
        ("link", "The fact-check link gives a 404."),
        ("other", ""),
    ]
    assert all("at" in r for r in reports)
    assert client.get(f"/posts/{post_id}").json()["score"]["trust_index"] == 50


def test_feedback_on_an_unknown_post_is_404_and_a_bad_body_400(client):
    assert client.post("/posts/x%3A1/helpful", json={"helpful": True}).json()["code"] == "not_found"
    assert (
        client.post("/posts/x%3A1/report", json={"problem": "link"}).json()["code"] == "not_found"
    )
    post_id = checked(client)
    for path, body in (
        (f"/posts/{post_id}/helpful", {"helpful": "yes"}),
        (f"/posts/{post_id}/helpful", {}),
        (f"/posts/{post_id}/report", {"problem": "spam"}),
        (f"/posts/{post_id}/report", {"problem": "other", "details": "x" * 1001}),
        (f"/posts/{post_id}/report", {"problem": "other", "extra": 1}),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 400 and response.json()["code"] == "invalid_request", body


def test_reports_are_limited_to_10_a_minute_per_ip(client):
    post_id = checked(client)
    headers = {"X-Forwarded-For": "203.0.113.9"}
    codes = [
        client.post(
            f"/posts/{post_id}/report", json={"problem": "other"}, headers=headers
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
            f"/posts/{post_id}/report",
            json={"problem": "other"},
            headers={"X-Forwarded-For": f"198.51.100.{i}, 203.0.113.77"},
        ).status_code
        for i in range(11)
    ]
    assert codes[:10] == [204] * 10 and codes[10] == 429


def test_a_result_says_its_reasons_are_ready_and_fact_checks_were_searched(client):
    result = client.post("/checks", json={"url": BUSES}).json()["result"]
    assert result["reasons_status"] == "ready"
    assert result["fact_check"]["searched"] is True
    assert result["fact_check"]["last_searched_at"] is not None
