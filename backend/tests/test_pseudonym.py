"""4.1.8.5 and 4.1.8.6: a post's pseudonym is random, 32 bytes as 64 lowercase hex digits, made
when the post document is first created, a failed check's document too. It does not change while
the document lives: every history entry and every ScoreRecorded event of the post carries it, and
the history route returns it. An entry is closed under the pseudonym it carries and no other, so
one without a pseudonym is refused. A post erased and checked again is a new document with a new
pseudonym (C.2). No key stands behind it, so the service starts even with none."""

import dataclasses
import re

import pytest
from fastapi.testclient import TestClient

from backend.adapters.chain import FakeChain
from backend.adapters.keys import Keys
from backend.adapters.store import HistoryEntry, new_post_key
from backend.main import create_app
from backend.pipeline.audit import ZERO, audit_fields, entry_hash
from backend.pipeline.chain_recorder import ChainRecorder
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings

from .conftest import FakeScheduler, FakeVerifier, ReadingStub, agree, auth, make_store, settled
from .invariants import SETTLED_BY_HAND, check_invariants
from .test_chain import DAY_1, Clock, checked, confirm, history, in_flight, make, run
from .test_check_life import BUSES_ID, StoppingGate
from .test_robustness import FOUND_FALSE, SCHED, FakeFactChecks, FakeGate

# 32 bytes in lowercase hex, written here rather than taken from the code under test.
HEX64 = re.compile(r"[0-9a-f]{64}")
BUSES = "https://x.com/sample_city_news/status/1845000000000000000"


def client_of(reader=None, gate=None) -> TestClient:
    """The service on its own store, with the fake chain and a still clock; the reader and the
    gate as given."""
    app = create_app(
        Settings(firebase_project_id="test", chain_receipt_wait_s=0),
        FakeVerifier(),
        store=make_store(),
        pipeline=Pipeline(
            reader=reader or ReadingStub(),
            gate=gate or FakeGate(),
            fact_checks=FakeFactChecks("error"),
        ),
        scheduler=FakeScheduler(),
        clock=Clock(),
        chain=FakeChain(),
        sleep=lambda seconds: None,
    )
    return settled(agree(TestClient(app)))


def vote(client, post_id, choice, token):
    sent = client.post(f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(token))
    assert sent.status_code == 200, sent.text


class XAnswersTheSecondTime(ReadingStub):
    """X does not answer the first read (table 4.9: unavailable), and answers every later one."""

    def __init__(self):
        self.reads = 0

    def read(self, url):
        self.reads += 1
        if self.reads == 1:
            raise RuntimeError("X answered 503")
        return super().read(url)


def test_a_pseudonym_is_32_random_bytes_in_lowercase_hex():
    made = {new_post_key() for _ in range(100)}
    assert len(made) == 100 and all(HEX64.fullmatch(key) for key in made)


def test_the_pseudonym_is_made_with_the_post_document_even_by_a_check_that_fails():
    """The registration makes the document, and with it the pseudonym; the check fails when X does
    not answer, and the document stays, without a result. The next check keeps its pseudonym, and
    the post's first entry takes it."""
    client = client_of(reader=XAnswersTheSecondTime())
    store = client.app.state.service.store
    failed = client.post("/checks", json={"url": BUSES})
    assert failed.status_code == 422 and failed.json()["reason"] == "unavailable"
    stored = store.get_post(BUSES_ID)
    assert stored.gate is None and stored.running_check_id is None
    assert HEX64.fullmatch(stored.post_key)
    assert store.entries_of(BUSES_ID) == []

    assert client.post("/checks", json={"url": BUSES}).status_code == 200
    body, [entry] = history(client, BUSES_ID)
    assert body["post_key"] == stored.post_key == store.get_post(BUSES_ID).post_key
    assert store.entries_of(BUSES_ID)[0].post_key == stored.post_key
    # The hash of the first entry is computed under it.
    fields = audit_fields({**entry, "real_votes": 0, "fake_votes": 0}, stored.post_key)
    assert entry_hash(fields) == entry["entry_hash"]


def test_a_post_the_gate_stopped_shows_the_pseudonym_its_first_entry_takes():
    """It has no entry yet, and the history route already returns the pseudonym stored with its
    document: after "Check anyway" the first entry carries that one (FR-RG-5)."""
    client = client_of(gate=StoppingGate())
    store = client.app.state.service.store
    assert checked(client) == BUSES_ID
    stored = store.get_post(BUSES_ID).post_key
    body, entries = history(client, BUSES_ID)
    assert entries == [] and body["post_key"] == stored and HEX64.fullmatch(stored)
    anyway = client.post("/checks", json={"url": BUSES, "override_gate": True})
    assert anyway.json()["result"]["score"] is not None
    body, [entry] = history(client, BUSES_ID)
    assert body["post_key"] == stored == store.get_post(BUSES_ID).post_key
    assert store.entries_of(BUSES_ID)[0].post_key == stored


def test_the_history_reads_the_posts_entries_once(monkeypatch):
    client = client_of()
    store = client.app.state.service.store
    post_id = checked(client)
    reads, entries_of = [], store.entries_of
    monkeypatch.setattr(store, "entries_of", lambda p: reads.append(p) or entries_of(p))
    assert len(history(client, post_id)[1]) == 1
    assert reads == [post_id]


def test_the_pseudonym_does_not_change_in_the_posts_life_and_every_entry_carries_it():
    """Votes, the daily close, an account's withdrawal of its vote on a later day, a verdict that
    closes the day's votes entry early, a correction, and the batches that put the entries on the
    chain: the document keeps the pseudonym it was made with, each entry carries it, each of the
    post's events is under it, and the history route returns it."""
    facts, clock, chain = FakeFactChecks("error"), Clock(), FakeChain()
    client = make(chain, clock, facts=facts)
    service = client.app.state.service
    store = service.store
    post_id = checked(client)
    key = store.get_post(post_id).post_key
    assert HEX64.fullmatch(key)

    def kept(*causes):
        assert store.get_post(post_id).post_key == key
        stored = store.entries_of(post_id)
        assert [e.cause for e in stored] == list(causes)
        assert [e.post_key for e in stored] == [key] * len(stored)
        assert history(client, post_id)[0]["post_key"] == key

    kept("first_check")
    vote(client, post_id, "real", "tok-alice")  # day 1's votes entry, open
    kept("first_check", "votes")
    clock.advance(days=1)
    run(client, "daily", day=DAY_1)  # closes it
    vote(client, post_id, "fake", "tok-participant")  # day 2's
    clock.advance(days=1)
    # The account goes the next day: its vote leaves the totals, and the change is that day's
    # votes entry, which closes the day before's.
    assert client.delete("/me", headers=auth("tok-participant")).status_code == 204
    kept("first_check", "votes", "votes", "votes")
    facts.mode, facts.found = "ok", FOUND_FALSE
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    kept("first_check", "votes", "votes", "votes", "fact_check")
    service.correct_fact_check(post_id)
    kept("first_check", "votes", "votes", "votes", "fact_check", "correction")
    clock.advance(days=1)
    run(client, "daily")
    assert all(e.entry_hash is not None for e in store.entries_of(post_id))

    for _ in range(20):
        summary = run(client, "batch")
        if summary["processed"] == 0 and in_flight(client) is None:
            break
        confirm(chain, int(clock().timestamp()))
    stored = store.entries_of(post_id)
    assert [e.chain_status for e in stored] == ["on_chain"] * len(stored)
    events = [e for e in chain.events if e["event"] == "ScoreRecorded"]
    assert {e["postKey"] for e in events} == {key}
    assert sorted(e["entryHash"] for e in events) == sorted(e.entry_hash for e in stored)
    kept("first_check", "votes", "votes", "votes", "fact_check", "correction")
    assert check_invariants(store, SETTLED_BY_HAND) == []


def test_a_new_entry_and_the_history_route_read_the_pseudonym_from_the_post_document():
    """C.8: the pseudonym of a new entry is read from the post document, and the history route
    gives the one the document holds (4.1.8.5, 4.1.8.6), never one an earlier entry carries. The
    service never gives a document another pseudonym than its entries'; the test does, so that
    the two differ: the route shows the document's at once, and the next entry takes it."""
    client = make(facts=FakeFactChecks("error"))
    store = client.app.state.service.store
    post_id = checked(client)
    [first] = store.entries_of(post_id)
    other = "cd" * 32
    assert HEX64.fullmatch(first.post_key) and first.post_key != other
    store.put_post(dataclasses.replace(store.get_post(post_id), post_key=other))
    assert history(client, post_id)[0]["post_key"] == other
    vote(client, post_id, "real", "tok-alice")  # the day's votes entry, a new one
    assert [(e.cause, e.post_key) for e in store.entries_of(post_id)] == [
        ("first_check", first.post_key),
        ("votes", other),
    ]


def test_a_post_erased_and_checked_again_is_a_new_document_with_a_new_pseudonym():
    """C.2: the erasure deletes the document, and with it the post's link to its pseudonym; the
    tombstone keeps the old one only to order its day's leaves (C.3). The next check makes a new
    document, with a new pseudonym and a history from seq 1."""
    client = make()
    service = client.app.state.service
    store = service.store
    post_id = checked(client)
    old = store.get_post(post_id).post_key
    service.erase_post(post_id)
    assert store.get_post(post_id) is None

    assert checked(client) == post_id
    new = store.get_post(post_id).post_key
    assert HEX64.fullmatch(new) and new != old
    body, [entry] = history(client, post_id)
    assert body["post_key"] == new and (entry["seq"], entry["cause"]) == (1, "first_check")
    leaves = {type(e).__name__: e.post_key for e in store.history_closed_on(DAY_1)}
    assert leaves == {"ErasedEntry": old, "HistoryEntry": new}


def open_entry(post_key) -> HistoryEntry:
    return HistoryEntry(
        "x:1",
        2,
        "2026-11-07T10:00:00Z",
        DAY_1,
        48,
        51,
        "votes",
        machine=48,
        real_votes=1,
        post_key=post_key,
        prev_hash=ZERO,
        chain_status="open",
    )


@pytest.mark.parametrize(
    "post_key",
    [None, "", "AB" * 32, "ab" * 31, "ab" * 33, "xy" * 32, "ab" * 32 + "\n"],
    ids=["none", "empty", "upper case", "short", "long", "not hex", "line end"],
)
def test_close_refuses_an_entry_without_a_pseudonym_and_changes_nothing(post_key):
    """Every entry is written with its post's pseudonym, and the recorder knows no other to hash
    it under: an entry without one, such as one stored before the pseudonym was kept with the
    post, is refused loudly rather than closed under a key of the recorder's making."""
    recorder = ChainRecorder(None, make_store(), Settings())
    entry = open_entry(post_key)
    with pytest.raises(ValueError, match="post_key"):
        recorder.close(entry)
    assert entry == open_entry(post_key)


def test_close_hashes_under_the_pseudonym_the_entry_carries():
    recorder = ChainRecorder(None, make_store(), Settings(), clock=Clock())
    key = "ab" * 32
    closed = recorder.close(open_entry(key))
    assert closed.post_key == key and closed.chain_status == "pending"
    assert closed.entry_hash == entry_hash(audit_fields(dataclasses.asdict(open_entry(key)), key))


def test_no_key_stands_behind_the_pseudonym_and_the_service_starts_with_none(monkeypatch):
    """4.1.8.5: a key would add no protection, only one more secret to rotate and destroy. Keys
    holds the three keys of 4.1.4.10, and the service starts with none in its environment,
    under the deployment's store setting too; its history still carries each post's pseudonym."""
    assert [f.name for f in dataclasses.fields(Keys)] == [
        "signing_key",
        "rpc_url",
        "fact_check_api_key",
    ]
    for name in ("CHAIN_PRIVATE_KEY", "CHAIN_RPC_URL", "FACTCHECK_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for setting in ("memory", "firestore"):
        app = create_app(
            Settings(firebase_project_id="test", store=setting),
            FakeVerifier(),
            store=make_store(),
            pipeline=Pipeline(reader=ReadingStub()),
            scheduler=FakeScheduler(),
        )
        client = TestClient(app)
        post_id = checked(client)
        stored = app.state.service.store.get_post(post_id).post_key
        assert history(client, post_id)[0]["post_key"] == stored and HEX64.fullmatch(stored)
