"""The recheck's review of expired rate-limit records (UC-15, table 4.4, NFR-PR-2): the TTL removes
a record within a day after it expires, and every recheck run also deletes what the TTL missed, the
records whose expiry is more than 31 days past. The design names the IP records; the records counted
per account expire the same way and are deleted with them. On the clock the test moves, on either
store."""

import json
import logging
from dataclasses import replace
from datetime import timedelta

import pytest

from backend import logs

from .conftest import count_documents
from .test_robustness import BUSES, SCHED, STEADY, Clock, make
from .test_store import get_document

EVENT = "expired_rate_limits_deleted"


@pytest.fixture
def lines(caplog):
    """Every JSON line logged so far, in order."""
    caplog.set_level(logging.INFO, logger=logs.LOGGER)

    def read() -> list[dict]:
        return [
            json.loads(record.getMessage())
            for record in caplog.records
            if record.name == logs.LOGGER and record.getMessage().startswith("{")
        ]

    return read


def events(lines) -> list[dict]:
    """The fields of every event of the review, without its name."""
    found = [dict(line) for line in lines() if line.get("event") == EVENT]
    for fields in found:
        del fields["event"]
    return found


def counted_days_ago(store, clock, key: str, days: int) -> None:
    """A rate-limit record for `key`, counted `days` before the clock's day: it expires at the end
    of that Malaysian day."""
    assert store.hit(key, 10, None, clock.now - timedelta(days=days)) is None


def left(store, keys) -> list[str]:
    """Which of `keys` still have a record."""
    return [key for key in keys if get_document(store, "rate_limits", key) is not None]


def recheck(client) -> dict:
    response = client.post("/internal/recheck", headers=SCHED)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_record_32_days_past_its_expiry_is_deleted_and_one_30_days_past_stays(lines):
    clock = Clock()
    client, _ = make(STEADY, clock=clock)
    store = client.app.state.service.store
    # The clock is at 12:00 in Kuala Lumpur, so a record counted 33 days ago expired 32.5 days
    # ago, and one counted 31 days ago expired 30.5 days ago.
    keys = ["checks__203.0.113.7", "reports__203.0.113.8", "checks__203.0.113.9"]
    counted_days_ago(store, clock, keys[0], 33)
    counted_days_ago(store, clock, keys[1], 33)
    counted_days_ago(store, clock, keys[2], 31)
    summary = recheck(client)
    assert left(store, keys) == ["checks__203.0.113.9"]
    assert events(lines) == [{"count": 2}]
    # The summary and the contract do not change.
    assert set(summary) == {"job", "started_at", "finished_at", "processed", "failed", "due_left"}


def test_an_accounts_record_goes_the_same_way(lines):
    """Its key holds an account id and the TTL should have removed it too: the review does not
    tell the kinds apart."""
    clock = Clock()
    client, _ = make(STEADY, clock=clock)
    store = client.app.state.service.store
    keys = ["votes__alice", "feedback__alice", "votes__bob"]
    counted_days_ago(store, clock, keys[0], 400)
    counted_days_ago(store, clock, keys[1], 33)
    counted_days_ago(store, clock, keys[2], 31)
    recheck(client)
    assert left(store, keys) == ["votes__bob"]
    assert events(lines) == [{"count": 2}]


def test_a_run_deletes_at_most_k_records_oldest_first_and_the_next_run_takes_the_rest(lines):
    clock = Clock()
    client, _ = make(replace(STEADY, recheck_batch=2), clock=clock)
    store = client.app.state.service.store
    keys = [f"checks__198.51.100.{n}" for n in range(3)]
    for n, key in enumerate(keys):
        counted_days_ago(store, clock, key, 40 + n)
    recheck(client)
    # The two oldest go first: the one counted 40 days ago is left.
    assert left(store, keys) == ["checks__198.51.100.0"]
    recheck(client)
    assert count_documents(store, "rate_limits") == 0
    assert events(lines) == [{"count": 2}, {"count": 1}]


def test_old_records_of_accounts_do_not_keep_the_ip_records_from_being_deleted(lines):
    """With more old records than one run deletes, every run still deletes, so the IP records
    behind them are reached."""
    clock = Clock()
    client, _ = make(replace(STEADY, recheck_batch=2), clock=clock)
    store = client.app.state.service.store
    counted_days_ago(store, clock, "votes__alice", 400)
    counted_days_ago(store, clock, "feedback__alice", 399)
    counted_days_ago(store, clock, "checks__203.0.113.7", 40)
    recheck(client)
    assert left(store, ["checks__203.0.113.7"]) == ["checks__203.0.113.7"]
    recheck(client)
    assert count_documents(store, "rate_limits") == 0


def test_the_record_a_check_leaves_is_deleted_once_it_is_32_days_past_its_expiry(lines):
    """The record the route itself writes for a check is one the review reaches."""
    clock = Clock()
    client, _ = make(STEADY, clock=clock)
    store = client.app.state.service.store
    forwarded = {"X-Forwarded-For": "203.0.113.20"}
    assert client.post("/checks", json={"url": BUSES}, headers=forwarded).status_code == 200
    assert count_documents(store, "rate_limits") == 1
    clock.advance(days=31)
    recheck(client)
    assert count_documents(store, "rate_limits") == 1
    clock.advance(days=2)
    recheck(client)
    assert count_documents(store, "rate_limits") == 0
    assert events(lines) == [{"count": 1}]


def test_a_run_with_nothing_to_delete_logs_nothing(lines):
    clock = Clock()
    client, _ = make(STEADY, clock=clock)
    counted_days_ago(client.app.state.service.store, clock, "checks__203.0.113.7", 1)
    recheck(client)
    assert events(lines) == []


def test_no_line_of_the_review_holds_a_key_an_address_or_an_account(lines):
    """4.1.7: the keys hold an IP address or an account id. The event has the count and nothing
    else, and no other line of the run names a key."""
    clock = Clock()
    client, _ = make(STEADY, clock=clock)
    store = client.app.state.service.store
    counted_days_ago(store, clock, "checks__203.0.113.7", 40)
    counted_days_ago(store, clock, "votes__alice", 40)
    recheck(client)
    assert events(lines) == [{"count": 2}]
    logged = json.dumps(lines())
    assert "203.0.113.7" not in logged and "alice" not in logged and "__" not in logged
