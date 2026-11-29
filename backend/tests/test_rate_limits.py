"""The rate limits of 4.1.7 and C.2: counted in the store per key over the clock minute and the
Malaysian day, held back in the instance's memory once refused, and answered 429 (503 for the
checks' daily limit D) with retry_after, through the API on a clock the test moves."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from backend.adapters.memory_store import MemoryStore
from backend.adapters.store import Refused
from backend.api.rate_limiter import RateLimiter
from backend.main import create_app
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import FakeScheduler, FakeVerifier, ReadingStub, agree, auth, make_store

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
# 18:00:30 in Kuala Lumpur: 30 s to the end of the minute, 21,570 s to the end of the day.
START = datetime(2026, 11, 7, 10, 0, 30, tzinfo=UTC)
SMALL = Settings(
    firebase_project_id="test",
    new_account_days=0,
    checks_per_minute=3,
    checks_per_day=5,
    votes_per_minute=2,
    votes_per_day=3,
    reports_per_minute=2,
    reports_per_day=3,
    feedback_per_minute=2,
)


class Clock:
    def __init__(self, now=START):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **delta):
        self.now += timedelta(**delta)


def make(store=None, clock=None, settings=SMALL):
    app = create_app(
        settings,
        FakeVerifier(),
        store=store or make_store(),
        pipeline=Pipeline(reader=ReadingStub()),
        scheduler=FakeScheduler(),
        clock=clock or Clock(),
    )
    return agree(TestClient(app))


def refused(response, status, code, retry_after):
    assert response.status_code == status, response.text
    body = response.json()
    assert (body["code"], body["retry_after"]) == (code, retry_after)
    assert response.headers["Retry-After"] == str(retry_after)


class CountingStore(MemoryStore):
    def __init__(self):
        super().__init__()
        self.hits = 0

    def hit(self, key, per_minute, per_day, now):
        self.hits += 1
        return super().hit(key, per_minute, per_day, now)


def test_a_refused_key_is_answered_from_memory_until_its_window_ends():
    """4.1.7: the memory layer holds back a key this instance saw refused, without a read."""
    store, clock = CountingStore(), Clock()
    limits = RateLimiter(store, clock)
    minute_end = START + timedelta(seconds=30)
    assert limits.hit("checks__1.2.3.4", 1, None) is None
    assert limits.hit("checks__1.2.3.4", 1, None) == Refused("minute", 30, minute_end)
    assert store.hits == 2
    clock.advance(seconds=10)
    assert limits.hit("checks__1.2.3.4", 1, None) == Refused("minute", 20, minute_end)
    assert limits.hit("checks__1.2.3.4", 1, None) == Refused("minute", 20, minute_end)
    assert store.hits == 2
    # Another key still goes to the store.
    assert limits.hit("checks__5.6.7.8", 1, None) is None
    assert store.hits == 3
    clock.advance(seconds=20)
    assert limits.hit("checks__1.2.3.4", 1, None) is None
    assert store.hits == 4


def test_a_held_key_goes_to_the_store_again_the_moment_its_window_ends():
    """The refusal's retry_after is rounded up to whole seconds; the key is held until the window
    itself ends, so a request a fraction of a second into the next minute is counted."""
    store = CountingStore()
    clock = Clock(START + timedelta(seconds=10, milliseconds=500))  # 19.5 s before the minute ends
    limits = RateLimiter(store, clock)
    assert limits.hit("checks__1.2.3.4", 1, None) is None
    assert limits.hit("checks__1.2.3.4", 1, None).retry_after == 20
    clock.advance(seconds=19, milliseconds=400)  # 0.1 s before the minute ends: still held
    assert limits.hit("checks__1.2.3.4", 1, None).retry_after == 1
    assert store.hits == 2
    clock.advance(milliseconds=300)  # 0.2 s into the next minute
    assert limits.hit("checks__1.2.3.4", 1, None) is None
    assert store.hits == 3


def test_checks_and_the_explanation_share_a_limit_and_the_daily_one_is_503():
    clock = Clock()
    client = make(clock=clock)
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    assert client.post("/checks", json={"url": BUSES}).status_code == 200
    assert client.get(f"/posts/{post_id}/explanation").status_code == 200
    refused(client.post("/checks", json={"url": BUSES}), 429, "rate_limited", 30)
    refused(client.get(f"/posts/{post_id}/explanation"), 429, "rate_limited", 30)
    clock.advance(seconds=30)
    assert client.post("/checks", json={"url": BUSES}).status_code == 200
    assert client.post("/checks", json={"url": BUSES}).status_code == 200
    # D is reached: until the end of the Malaysian day, 503 service_unavailable (C.2).
    refused(client.post("/checks", json={"url": BUSES}), 503, "service_unavailable", 21540)
    refused(client.get(f"/posts/{post_id}/explanation"), 503, "service_unavailable", 21540)
    # Another address has its own count.
    other = {"X-Forwarded-For": "203.0.113.9"}
    assert client.post("/checks", json={"url": BUSES}, headers=other).status_code == 200
    clock.advance(hours=6)
    assert client.post("/checks", json={"url": BUSES}).status_code == 200


def test_votes_are_limited_per_account_by_the_minute_and_the_day():
    clock = Clock()
    client = make(clock=clock, settings=replace(SMALL, checks_per_minute=30, checks_per_day=1000))
    posts = [client.post("/checks", json={"text": f"Claim number {n}."}).json() for n in range(4)]
    clock.advance(minutes=1)

    def vote(n, token="tok-alice"):
        url = f"/posts/{posts[n]['post_id']}/vote"
        return client.post(url, json={"vote": "real"}, headers=auth(token))

    assert vote(0).status_code == 200 and vote(1).status_code == 200
    refused(vote(2), 429, "rate_limited", 30)
    assert vote(2, "tok-bob").status_code == 200
    clock.advance(seconds=30)
    assert vote(2).status_code == 200
    refused(vote(3), 429, "rate_limited", 21480)


def test_reports_are_limited_per_address_by_the_minute_and_the_day():
    clock = Clock()
    client = make(clock=clock)
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    url = f"/posts/{post_id}/reports"

    def report(note):
        return client.post(url, json={"option": "other", "note": note})

    assert report("a").status_code == 204 and report("b").status_code == 204
    refused(report("c"), 429, "rate_limited", 30)
    clock.advance(seconds=30)
    assert report("c").status_code == 204
    refused(report("d"), 429, "rate_limited", 21540)
    clock.advance(hours=6)
    assert report("d").status_code == 204


def test_feedback_is_limited_per_account_by_the_minute_only():
    clock = Clock()
    client = make(clock=clock)
    post_id = client.post("/checks", json={"url": BUSES}).json()["post_id"]
    url = f"/posts/{post_id}/feedback"

    def answer(token="tok-participant"):
        return client.post(url, json={"helpful": True}, headers=auth(token))

    for _ in range(3):
        assert answer().status_code == 204 and answer().status_code == 204
        refused(answer(), 429, "rate_limited", 30)
        assert answer("tok-alice").status_code == 204
        clock.advance(minutes=1)
    # Without a token nothing is written, so nothing is counted.
    for _ in range(5):
        assert client.post(url, json={"helpful": True}).status_code == 204


def test_two_instances_over_one_store_share_a_count():
    """4.1.7: the count is in the database, so the limit holds across instances."""
    store, clock = make_store(), Clock()
    first, second = make(store, clock), make(store, clock)
    assert first.post("/checks", json={"url": BUSES}).status_code == 200
    assert second.post("/checks", json={"url": BUSES}).status_code == 200
    assert first.post("/checks", json={"url": BUSES}).status_code == 200
    refused(second.post("/checks", json={"url": BUSES}), 429, "rate_limited", 30)
