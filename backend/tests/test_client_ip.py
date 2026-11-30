"""The address the rate limits count is the one Cloud Run appends to X-Forwarded-For, never one
the caller wrote (FR-VT-4, system design 4.3.3)."""

from dataclasses import dataclass, field

import pytest

from backend.api.rate_limiter import client_ip


@dataclass
class Peer:
    host: str


@dataclass
class FakeRequest:
    headers: dict
    client: Peer | None = field(default_factory=lambda: Peer("10.0.0.1"))


def test_the_last_entry_is_the_one_cloud_run_appended():
    assert client_ip(FakeRequest({"X-Forwarded-For": "1.2.3.4, 203.0.113.5"})) == "203.0.113.5"
    assert client_ip(FakeRequest({"X-Forwarded-For": "203.0.113.5"})) == "203.0.113.5"


@pytest.mark.threat("check_abuse")
def test_a_forged_prefix_changes_nothing():
    forged = FakeRequest({"X-Forwarded-For": "198.51.100.9, 198.51.100.10, 203.0.113.5"})
    assert client_ip(forged) == client_ip(FakeRequest({"X-Forwarded-For": "203.0.113.5"}))


def test_without_the_header_the_peer_counts():
    assert client_ip(FakeRequest({})) == "10.0.0.1"
    assert client_ip(FakeRequest({}, client=None)) == ""
