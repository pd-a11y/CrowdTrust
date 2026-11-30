import pytest

from backend.service.post_id import text_post_id

from .conftest import auth

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"


def test_a_link_is_read_scored_and_then_served_from_the_store(client):
    first = client.post("/checks", json={"url": BUSES + "?s=20"}).json()
    assert first["status"] == "done" and first["from_cache"] is False
    result = first["result"]
    assert result["post"]["post_id"] == "x:1845000000000000000"
    assert result["post"]["author_handle"] == "sample_city_news"
    assert result["score"]["trust_index"] == 50 and result["score"]["band"] == "uncertain"
    again = client.post("/checks", json={"url": BUSES.replace("x.com", "twitter.com")}).json()
    assert again["from_cache"] is True and again["post_id"] == first["post_id"]


def test_reasons_add_up_to_the_blended_index(client):
    result = client.post("/checks", json={"url": BUSES}).json()["result"]
    total = result["reasons"]["baseline"] + sum(i["effect"] for i in result["reasons"]["items"])
    assert total == result["score"]["blended_index"]


def test_a_private_link_answers_422_whatever_page_text_it_carries(client):
    # Table 4.9: private and deleted are normal results, and the page text is dropped.
    url = "https://x.com/sample_city_news/status/999"
    for body in ({"url": url}, {"url": url, "page_text": "Text the page shows."}):
        response = client.post("/checks", json=body)
        assert response.status_code == 422, body
        assert response.json()["code"] == "post_unreadable"
        assert response.json()["reason"] == "private"


@pytest.mark.threat("client_post_text")
def test_a_link_x_did_not_answer_for_uses_page_text_under_the_texts_id(client):
    # 4.1.3, table 4.9: the page text is checked as a pasted text would be, and its result is kept
    # under the text's id, never the post's.
    url = "https://x.com/sample_city_news/status/998"
    missing = client.post("/checks", json={"url": url})
    assert missing.status_code == 422 and missing.json()["reason"] == "unavailable"
    page = client.post("/checks", json={"url": url, "page_text": "Text the page shows."}).json()
    post = page["result"]["post"]
    assert page["post_id"] == post["post_id"] == text_post_id("Text the page shows.")
    assert (post["source"], post["read_via"], post["url"], post["author_handle"]) == (
        "text",
        "page_text",
        None,
        None,
    )
    assert client.get("/posts/x:998").status_code == 404


@pytest.mark.threat("untrusted_rendering")
def test_other_links_are_unsupported(client):
    response = client.post("/checks", json={"url": "https://www.facebook.com/some/post"})
    assert response.status_code == 422 and response.json()["reason"] == "unsupported_link"


@pytest.mark.threat("client_post_text")
def test_pasted_text_gets_its_hash_id_and_no_source_score(client):
    result = client.post("/checks", json={"text": " Buses are free​ from Monday. "}).json()["result"]
    assert result["post"]["post_id"].startswith("text:")
    assert result["post"]["read_via"] == "pasted" and result["machine"]["s"] is None
    same = client.post("/checks", json={"text": "Buses are free from Monday."}).json()
    assert same["from_cache"] is True


def test_malformed_requests_are_400_invalid_request(client):
    for body in (
        {},
        {"url": BUSES, "text": "x"},
        {"text": "x", "page_text": "y"},
        {"text": "x", "extra": 1},
        {"text": "x" * 5001},
    ):
        response = client.post("/checks", json=body)
        assert response.status_code == 400 and response.json()["code"] == "invalid_request", body


def test_a_bad_token_is_401_but_no_token_is_fine(client):
    assert client.post("/checks", json={"url": BUSES}).status_code == 200
    assert client.post("/checks", json={"url": BUSES}, headers=auth("forged")).status_code == 401


@pytest.mark.threat("check_abuse")
def test_checks_are_limited_to_30_a_minute_per_ip(client):
    headers = {"X-Forwarded-For": "203.0.113.7"}
    codes = [
        client.post("/checks", json={"url": BUSES}, headers=headers).status_code for _ in range(31)
    ]
    assert codes[:30] == [200] * 30 and codes[30] == 429


def test_history_starts_with_the_first_check(client):
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    entries = client.get(f"/posts/{post_id}/history").json()["entries"]
    assert [(e["cause"], e["before"], e["after"], e["chain_status"]) for e in entries] == [
        ("first_check", None, 50, "pending")
    ]
