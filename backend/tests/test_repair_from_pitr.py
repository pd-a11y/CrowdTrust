"""The point repair from point-in-time recovery (system design 4.2.5, C.2):
tools/repair_from_pitr.py on a stand-in store that keeps two versions of each document, the one at
the minute and the one now (the memory store keeps no past, and the emulator's support for a past
read is not documented); and FirestoreStore's two methods for it, on the stand-in client of
test_store_timeout and, for the transaction that writes, on the emulator."""

import copy
import os
import uuid
from dataclasses import asdict
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from backend.adapters.firestore_store import FirestoreStore, _Access
from backend.adapters.store import HistoryEntry, StoreUnavailable, author_tombstone
from backend.main import create_app
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings
from tools import repair_from_pitr

from .conftest import FakeScheduler, FakeVerifier, ReadingStub, make_store
from .test_chain import BUSES, Clock
from .test_check_life import BUSES_ID
from .test_store_timeout import Ref, Transaction, bounded, store

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
AT = "2026-12-01T03:14"
MINUTE = datetime(2026, 12, 1, 3, 14, tzinfo=UTC)


class TwoVersions:
    """A store with the documents as they were at the minute (`then`) and as they are (`now`),
    keyed by (collection, id), and the history entries as they are now. `meanwhile` holds what
    other writers do between the script's reads and its writes."""

    def __init__(self, then: dict, now: dict, entries=()):
        self.then = copy.deepcopy(then)
        self.now = copy.deepcopy(now)
        self.entries = list(entries)
        self.asked: list[datetime | None] = []
        self.written: list[tuple[str, str, dict]] = []
        self.meanwhile: dict = {}
        self.unreadable: Exception | None = None
        self.unwritable: Exception | None = None

    def document_at(self, collection, key, moment):
        self.asked.append(moment)
        if moment is not None and self.unreadable:
            raise self.unreadable
        versions = self.now if moment is None else self.then
        return copy.deepcopy(versions.get((collection, key)))

    def write_documents(self, documents):
        """As FirestoreStore's: every document, or none when one is no longer its `expected`."""
        if self.unwritable:
            raise self.unwritable
        self.now.update(copy.deepcopy(self.meanwhile))
        moved = [
            (collection, key)
            for collection, key, _, expected in documents
            if self.now.get((collection, key)) != expected
        ]
        if not moved:
            for collection, key, data, _ in documents:
                self.written.append((collection, key, data))
                self.now[(collection, key)] = copy.deepcopy(data)
        return moved

    def entries_of(self, post_id):
        return sorted((e for e in self.entries if e.post_id == post_id), key=lambda e: e.seq)


def entry(post_id: str, seq: int, at: str) -> HistoryEntry:
    return HistoryEntry(post_id, seq, at, "2026-12-01", None, 40, "first_check")


POST_THEN = {"post": {"post_id": "x:1"}, "recheck_due": "2026-12-02", "history_seq": 1}
POST_NOW = {"post": {"post_id": "x:1"}, "recheck_due": "1970-01-01", "history_seq": 1}
ENTRY_THEN = {"post_id": "x:1", "seq": 1, "after": 40, "chain_status": "pending"}
ENTRY_NOW = {"post_id": "x:1", "seq": 1, "after": 41, "chain_status": "pending"}
CHECK = {"post_id": "x:1", "state": "done"}
USER_THEN = {"email": "reader@example.com", "reputation": 300}
USER_NOW = {"email": "someone.else@example.com", "reputation": 0}
# The post y:2: its votes entry was open at the minute and was closed, then recorded, after it;
# no vote arrived since, so the entry's `at` is still before the minute (table 4.7, C.1).
Y_POST_THEN = {"post": {"post_id": "y:2"}, "recheck_due": "2026-12-02", "history_seq": 2}
Y_POST_NOW = {"post": {"post_id": "y:2"}, "recheck_due": "1970-01-01", "history_seq": 2}
OPEN = {"post_id": "y:2", "seq": 1, "after": 55, "chain_status": "open"}
CLOSED = {
    **OPEN,
    "chain_status": "pending",
    "entry_hash": "ab" * 32,
    "closed_at": "2026-12-01T04:00:00Z",
}
PENDING = {
    "post_id": "y:2",
    "seq": 2,
    "after": 60,
    "chain_status": "pending",
    "entry_hash": "cd" * 32,
}
ON_CHAIN = {**PENDING, "chain_status": "on_chain", "tx_hash": "0x" + "12" * 32}
ANCHOR = {"day": "2026-11-30", "merkle_root": "ef" * 32, "tx_hash": None}
ANCHOR_SENT = {**ANCHOR, "tx_hash": "0x" + "34" * 32}


def stand_in(entries=None) -> TwoVersions:
    """x:1 had a wrong recheck_due written after the minute, and its only entry a wrong score; a
    check that did not change; a user whose two fields changed; a vote deleted since the minute;
    an account deleted since and an author removed since; the post y:2, whose entries were closed
    and recorded since; a day's root sent since."""
    vote = {"post_id": "x:1", "uid": "alice", "vote": "real"}
    then = {
        ("posts", "x:1"): POST_THEN,
        ("history", "x:1__1"): ENTRY_THEN,
        ("checks", "c-1"): CHECK,
        ("users", "u-1"): USER_THEN,
        ("votes", "x:1__alice"): vote,
        ("users", "u-2"): {"email": "left@example.com", "reputation": 250},
        ("authors", "gone"): {"handle": "gone", "posts": 3},
        ("posts", "y:2"): Y_POST_THEN,
        ("history", "y:2__1"): OPEN,
        ("history", "y:2__2"): PENDING,
        ("day_anchors", "2026-11-30"): ANCHOR,
    }
    now = {
        ("posts", "x:1"): POST_NOW,
        ("history", "x:1__1"): ENTRY_NOW,
        ("checks", "c-1"): CHECK,
        ("users", "u-1"): USER_NOW,
        ("users", "u-2"): {
            "deleted_at": "2026-12-01T05:00:00Z",
            "expires_at": "2026-12-02T05:00:00Z",
        },
        ("authors", "gone"): author_tombstone("gone"),
        ("posts", "y:2"): Y_POST_NOW,
        ("history", "y:2__1"): CLOSED,
        ("history", "y:2__2"): ON_CHAIN,
        ("day_anchors", "2026-11-30"): ANCHOR_SENT,
    }
    if entries is None:
        entries = [entry("x:1", 1, "2026-12-01T02:00:00Z")]
    early = [entry("y:2", 1, "2026-12-01T01:00:00Z"), entry("y:2", 2, "2026-12-01T01:30:00Z")]
    return TwoVersions(then, now, [*entries, *early])


def repair(s: TwoVersions, *args: str) -> int:
    return repair_from_pitr.main([*args, "--at", AT], store=s, now=NOW)


def test_the_preview_prints_what_differs_and_writes_nothing(capsys):
    s = stand_in()
    assert repair(s, "posts/x:1", "checks/c-1") == 0
    out = capsys.readouterr().out
    assert 'recheck_due: then "2026-12-02", now "1970-01-01"' in out
    assert "posts/x:1: 1 field(s) differ" in out
    assert "checks/c-1: 0 field(s) differ" in out
    assert "Would write back 1 document(s) (nothing written" in out
    assert s.written == []


def test_with_yes_each_changed_document_is_written_back_as_it_was(capsys):
    s = stand_in()
    assert repair(s, "posts/x:1", "history/x:1__1", "checks/c-1", "--yes") == 0
    assert s.written == [("posts", "x:1", POST_THEN), ("history", "x:1__1", ENTRY_THEN)]
    assert s.now[("posts", "x:1")] == POST_THEN
    out = capsys.readouterr().out
    assert "written back: posts/x:1" in out and "written back: history/x:1__1" in out
    assert "checks/c-1" not in out.split("written back:", 1)[1]


def test_documents_that_do_not_differ_start_no_write(capsys):
    s = stand_in()
    s.unwritable = AssertionError("nothing differs, so nothing is written")
    assert repair(s, "checks/c-1", "--yes") == 0
    assert "written back" not in capsys.readouterr().out


def test_each_document_is_read_at_the_minute_in_utc():
    s = stand_in()
    assert (
        repair_from_pitr.main(["checks/c-1", "--at", "2026-12-01T11:14+08:00"], store=s, now=NOW)
        == 0
    )
    assert s.asked == [MINUTE, None]


def test_a_document_named_twice_is_read_and_written_once():
    s = stand_in()
    assert repair(s, "posts/x:1", "posts/x:1", "--yes") == 0
    assert s.asked == [MINUTE, None]
    assert s.written == [("posts", "x:1", POST_THEN)]


def test_a_users_values_are_never_printed(capsys):
    s = stand_in()
    assert repair(s, "users/u-1") == 0
    out = capsys.readouterr().out
    assert "users/u-1: 2 field(s) differ" in out
    assert "  email\n" in out and "  reputation\n" in out
    for value in ("reader@example.com", "someone.else", "300"):
        assert value not in out
    assert repair(s, "users/u-1", "--yes") == 0
    assert s.written == [("users", "u-1", USER_THEN)]
    assert "example.com" not in capsys.readouterr().out


LATER = [entry("x:1", 1, "2026-12-01T02:00:00Z"), entry("x:1", 2, "2026-12-01T03:14:20Z")]
ON_THE_CHAIN = "it was closed, sent or recorded on the chain after that minute"


@pytest.mark.parametrize(
    "documents, at, entries, reason",
    [
        (["sessions/a"], AT, None, "sessions/a: not <collection>/<id>"),
        (["posts"], AT, None, "posts: not <collection>/<id>"),
        ([], "2026-12-01T03:14:30", None, "not a whole minute"),
        ([], "the day before", None, "not a time"),
        ([], "2026-12-01T10:01", None, "in the future"),
        ([], "2026-11-24T09:59", None, "older than 7 days"),
        (["checks/c-2"], AT, None, "checks/c-2: did not exist at that minute"),
        (["posts/x:1"], AT, LATER, "has history entries written after that minute (2)"),
        (["history/x:1__1"], AT, LATER, "the post x:1 has history entries written after"),
        (["votes/x:1__alice"], AT, None, "votes/x:1__alice: does not exist now"),
        (["users/u-2"], AT, None, "users/u-2: the account was deleted after that minute"),
        (["authors/gone"], AT, None, "authors/gone: the author's record was removed after"),
        (["history/y:2__1"], AT, None, f"history/y:2__1: {ON_THE_CHAIN}"),
        (["history/y:2__2"], AT, None, f"history/y:2__2: {ON_THE_CHAIN}"),
        (["day_anchors/2026-11-30"], AT, None, f"day_anchors/2026-11-30: {ON_THE_CHAIN}"),
    ],
)
def test_each_refusal_stops_the_whole_call_before_any_write(capsys, documents, at, entries, reason):
    """One refused document, minute or collection, and the valid documents beside it are not
    written either. Nothing of the refused document is printed but its name and the reason."""
    s = stand_in(entries)
    s.unwritable = AssertionError("a refused call writes nothing")
    call = ["checks/c-1", "users/u-1", *documents, "--at", at, "--yes"]
    assert repair_from_pitr.main(call, store=s, now=NOW) == 1
    out = capsys.readouterr().out
    assert out.startswith("refused:") and reason in out
    assert "example.com" not in out
    assert s.written == []


CHAIN_JOBS_WRITE = [
    ("history", "entry_hash"),
    ("history", "chain_status"),
    ("history", "closed_at"),
    ("history", "batch_id"),
    ("history", "tx_hash"),
    ("history", "recorded_at"),
    ("day_anchors", "tx_hash"),
    ("day_anchors", "recorded_at"),
]


@pytest.mark.parametrize("collection, name", CHAIN_JOBS_WRITE)
def test_a_change_of_any_field_the_chain_jobs_write_refuses_the_document(capsys, collection, name):
    """C.1 and FR-HS-7: closing an entry writes its hash, its status and the time; recording it
    writes the batch, the transaction and the block's time; a day's root gets its transaction and
    the block's time. One of them changed since the minute, and no entry is later than it."""
    key = "x:1__1" if collection == "history" else "2026-11-30"
    then = {(collection, key): {"after": 40}}
    now = {(collection, key): {"after": 41, name: "written since"}}
    s = TwoVersions(then, now, [entry("x:1", 1, "2026-12-01T02:00:00Z")])
    assert repair(s, f"{collection}/{key}", "--yes") == 1
    assert ON_THE_CHAIN in capsys.readouterr().out and s.written == []


def test_every_refused_document_is_named_at_once(capsys):
    s = stand_in()
    assert repair(s, "votes/x:1__alice", "checks/c-1", "users/u-2", "--yes") == 1
    out = capsys.readouterr().out
    assert "votes/x:1__alice: does not exist now" in out
    assert "users/u-2: the account was deleted" in out
    assert "checks/c-1" not in out


def test_more_documents_than_one_transaction_takes_are_refused_before_any_read(capsys):
    s = stand_in()
    most = [f"checks/c-{number}" for number in range(repair_from_pitr.AT_ONCE)]
    assert repair(s, *most, "checks/one-more") == 1
    assert "101 documents: one call takes at most 100" in capsys.readouterr().out
    assert s.asked == []


def test_the_votes_entry_of_the_day_moves_with_each_vote_so_a_later_vote_refuses_the_post(capsys):
    """Table 4.7: the open votes entry takes the time of the day's last vote."""
    s = stand_in([entry("x:1", 1, "2026-12-01T03:13:00Z"), entry("x:1", 2, "2026-12-01T09:00:00Z")])
    assert repair(s, "posts/x:1", "--yes") == 1
    assert "(2)" in capsys.readouterr().out and s.written == []


def test_a_post_with_no_entry_after_the_minute_is_repaired():
    s = stand_in([entry("x:1", 1, "2026-12-01T03:14:00Z")])
    assert repair(s, "posts/x:1", "--yes") == 0
    assert s.written == [("posts", "x:1", POST_THEN)]


def test_a_post_whose_entries_were_only_closed_and_recorded_since_is_repaired():
    """Closing an entry and recording it write the entry alone (C.1): the post's document is what
    it was, so it can go back while its entries cannot."""
    s = stand_in()
    assert repair(s, "posts/y:2", "--yes") == 0
    assert s.written == [("posts", "y:2", Y_POST_THEN)]


def test_the_whole_database_is_named_when_a_post_or_a_closed_entry_is_refused(capsys):
    s = stand_in(LATER)
    assert repair(s, "posts/x:1") == 1
    assert "infra/restore.sh" in capsys.readouterr().out
    assert repair(s, "history/y:2__1") == 1
    assert "infra/restore.sh" in capsys.readouterr().out


def test_a_document_that_changed_after_it_was_read_stops_every_write_of_the_call(capsys):
    """A vote lands on the post between the script's reads and its writes: the post is not
    overwritten, and the entry beside it is not written without it."""
    s = stand_in()
    voted = {**POST_NOW, "real_votes": 1}
    s.meanwhile = {("posts", "x:1"): voted}
    assert repair(s, "posts/x:1", "history/x:1__1", "--yes") == 1
    out = capsys.readouterr().out
    assert "changed while the script ran: posts/x:1" in out
    assert "changed while the script ran: history" not in out
    assert "nothing written: run the preview again" in out
    assert "written back" not in out
    assert s.written == []
    assert s.now[("posts", "x:1")] == voted and s.now[("history", "x:1__1")] == ENTRY_NOW


def test_a_document_removed_after_it_was_read_is_not_made_again(capsys):
    s = stand_in()
    s.meanwhile = {("posts", "x:1"): None}
    assert repair(s, "posts/x:1", "--yes") == 1
    assert "changed while the script ran: posts/x:1" in capsys.readouterr().out
    assert s.written == [] and s.now[("posts", "x:1")] is None


def test_a_minute_the_database_cannot_be_read_at_is_refused_with_the_window(capsys):
    """After a restore the database keeps no version from before it: the server refuses the read,
    and the script says where the earlier minutes are."""
    s = stand_in()
    s.unreadable = StoreUnavailable("InvalidArgument: 400 read time is too old")
    assert repair(s, "posts/x:1", "--yes") == 1
    out = capsys.readouterr().out
    assert out.startswith("refused: the database could not be read: InvalidArgument: 400 read")
    assert "earliestVersionTime" in out and "the old database" in out
    assert s.written == []


def test_a_store_that_does_not_answer_the_write_is_reported_and_nothing_is_written(capsys):
    s = stand_in()
    s.unwritable = StoreUnavailable("the transaction was aborted 5 times")
    assert repair(s, "posts/x:1", "--yes") == 1
    out = capsys.readouterr().out
    assert "nothing written: the store did not answer (the transaction was aborted 5 times)" in out
    assert "written back" not in out


class XStopsAnswering(ReadingStub):
    """X answers the first read of a post and none after it (table 4.9: unavailable)."""

    def __init__(self):
        self.reads = 0

    def read(self, url):
        self.reads += 1
        if self.reads > 1:
            raise RuntimeError("X answered 503")
        return super().read(url)


@pytest.mark.parametrize("scored_again", [False, True], ids=["no result", "scored again"])
def test_a_post_erased_and_checked_again_never_gets_its_old_pseudonym_back(capsys, scored_again):
    """4.1.8.5, UC-12: once a post is erased, nothing in the database links it to its records on
    the chain. The post is checked before the minute, then erased and checked again after it:
    that check makes a new document with a new pseudonym, even when it ends without a result and
    writes no entry, which no other refusal would catch. Written back, the post's document or its
    first entry as they were at the minute would give the post its old pseudonym again, and its
    next entries would be recorded under it. The reason is the erasure, not the later entry."""
    clock = Clock(datetime(2026, 12, 1, 3, 0, tzinfo=UTC))
    client = TestClient(
        create_app(
            Settings(firebase_project_id="test"),
            FakeVerifier(),
            store=make_store(),
            pipeline=Pipeline(reader=ReadingStub() if scored_again else XStopsAnswering()),
            scheduler=FakeScheduler(),
            clock=clock,
        )
    )
    service = client.app.state.service
    held = service.store
    assert client.post("/checks", json={"url": BUSES}).status_code == 200
    post, first = ("posts", BUSES_ID), ("history", f"{BUSES_ID}__1")
    then = {post: asdict(held.get_post(BUSES_ID)), first: asdict(held.get_entry(BUSES_ID, 1))}
    clock.advance(hours=6)
    service.erase_post(BUSES_ID)
    again = client.post("/checks", json={"url": BUSES})
    assert again.status_code == (200 if scored_again else 422), again.text
    now = {post: asdict(held.get_post(BUSES_ID))}
    if scored_again:
        now[first] = asdict(held.get_entry(BUSES_ID, 1))
    old = then[post]["post_key"]
    assert now[post]["post_key"] != old
    s = TwoVersions(then, now, held.entries_of(BUSES_ID))
    s.unwritable = AssertionError("an erased post's documents are never written back")
    documents = [f"posts/{BUSES_ID}"] + ([f"history/{BUSES_ID}__1"] if scored_again else [])
    assert repair(s, *documents, "--yes") == 1
    out = capsys.readouterr().out
    assert out.startswith("refused:")
    for document in documents:
        assert f"{document}: the post was erased after that minute and checked again" in out
    assert "history entries written after" not in out
    assert old not in out and s.written == []


def test_the_script_refuses_an_env_that_is_not_productions(tmp_path, monkeypatch):
    monkeypatch.setenv("CROWDTRUST_STORE", "memory")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
    env = tmp_path / "prod.env"
    env.write_text("CROWDTRUST_STORE=memory\n", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        repair_from_pitr.main(["posts/x:1", "--at", AT, "--env", str(env)])
    assert stopped.value.code == 2


# ---- FirestoreStore's two methods, on the stand-in client


def test_the_firestore_store_reads_at_the_moment_and_now():
    """Each read has the store's limit (table 4.9); the read at a moment passes it as
    `read_time`, and a read now passes none."""
    s = store()
    assert s.document_at("posts", "x:1", MINUTE) is None
    assert s.document_at("posts", "x:1", None) is None
    (past, past_kwargs), (now, now_kwargs) = s.db.calls
    assert (past, now) == ("get", "get")
    assert past_kwargs["read_time"] == MINUTE and "read_time" not in now_kwargs
    assert bounded(past_kwargs) and bounded(now_kwargs)


class Refusing(Ref):
    """A document the server refuses to read, as it does for a moment it no longer keeps."""

    def get(self, **kwargs):
        from google.api_core import exceptions as gexc

        raise gexc.InvalidArgument("read time is too old")


class RefusingCollection:
    def document(self, key):
        return Refusing([])


def test_a_read_the_server_refuses_is_a_store_unavailable_with_the_servers_words():
    s = store()
    s.db.collection = lambda name: RefusingCollection()
    with pytest.raises(StoreUnavailable, match="InvalidArgument: 400 read time is too old"):
        s.document_at("posts", "x:1", MINUTE)


class Held(Ref):
    """A document reference whose document is `data`, or is missing when `data` is None."""

    def __init__(self, calls, data):
        super().__init__(calls)
        self.data = data

    def get(self, **kwargs):
        self.calls.append(("get", kwargs))
        return HeldSnapshot(self.data)


class HeldSnapshot:
    def __init__(self, data):
        self.exists = data is not None
        self.data = data

    def to_dict(self):
        return copy.deepcopy(self.data)


class Writes(Transaction):
    """The stand-in transaction, which also keeps what was set."""

    def __init__(self, calls):
        super().__init__(calls)
        self.sets = []

    def set(self, ref, data):
        super().set(ref, data)
        self.sets.append((ref, data))


def test_the_transaction_writes_every_document_while_each_is_the_version_that_was_read():
    s = store()
    tx = Writes(s.db.calls)
    one, two = Held(s.db.calls, {"a": 1}), Held(s.db.calls, {"b": 2})
    items = [(one, {"a": 1}, {"a": 0}), (two, {"b": 2}, {"b": 0})]
    assert _Access(s, tx).replace_documents(items) == []
    assert [made for made, _ in s.db.calls] == ["get", "get", "tx.set", "tx.set"]
    for _, kwargs in s.db.calls[:2]:
        assert kwargs["transaction"] is tx and bounded(kwargs)
    assert tx.sets == [(one, {"a": 0}), (two, {"b": 0})]


@pytest.mark.parametrize("held", [{"b": 3}, None], ids=["changed", "gone"])
def test_the_transaction_writes_nothing_when_one_document_is_no_longer_that_version(held):
    s = store()
    tx = Writes(s.db.calls)
    items = [
        (Held(s.db.calls, {"a": 1}), {"a": 1}, {"a": 0}),
        (Held(s.db.calls, held), {"b": 2}, {"b": 0}),
    ]
    assert _Access(s, tx).replace_documents(items) == [1]
    assert tx.sets == []


class HeldCollection:
    """A collection each of whose documents is `data`."""

    def __init__(self, calls, data):
        self.calls = calls
        self.data = data

    def document(self, key):
        return Held(self.calls, self.data)


def test_the_store_names_the_documents_that_changed_and_writes_none():
    """FirestoreStore.write_documents on a transaction that runs its body once: the history
    entry is no longer the version the caller read."""
    s = store()
    tx = Writes(s.db.calls)
    s.transaction = lambda body: body(_Access(s, tx))
    held = {"posts": {"a": 1}, "history": {"b": 3}}
    s.db.collection = lambda name: HeldCollection(s.db.calls, held[name])
    documents = [("posts", "x:1", {"a": 0}, {"a": 1}), ("history", "x:1__1", {"b": 0}, {"b": 2})]
    assert s.write_documents(documents) == [("history", "x:1__1")]
    assert tx.sets == []
    held["history"] = {"b": 2}
    assert s.write_documents(documents) == []
    assert [data for _, data in tx.sets] == [{"a": 0}, {"b": 0}]


# ---- the transaction itself, on the emulator

ON_THE_EMULATOR = pytest.mark.skipif(
    os.environ.get("CROWDTRUST_TEST_STORE") != "firestore",
    reason="the conditional write is one Firestore transaction: on the emulator only",
)


@ON_THE_EMULATOR
def test_the_firestore_store_writes_all_the_documents_or_none():
    s = FirestoreStore(
        project=os.environ.get("GOOGLE_CLOUD_PROJECT", "demo-crowdtrust"),
        prefix=f"r{uuid.uuid4().hex[:10]}_",
    )
    s._col("posts").document("x:1").set(POST_NOW)
    s._col("history").document("x:1__1").set(ENTRY_NOW)
    both = [
        ("posts", "x:1", POST_THEN, POST_NOW),
        ("history", "x:1__1", ENTRY_THEN, ENTRY_NOW),
    ]
    # A vote landed on the post after it was read: neither document is written.
    s._col("posts").document("x:1").set({**POST_NOW, "real_votes": 1})
    assert s.write_documents(both) == [("posts", "x:1")]
    assert s.document_at("posts", "x:1", None) == {**POST_NOW, "real_votes": 1}
    assert s.document_at("history", "x:1__1", None) == ENTRY_NOW
    # A document that is gone is not made again.
    assert s.write_documents([("checks", "c-9", CHECK, CHECK)]) == [("checks", "c-9")]
    assert s.document_at("checks", "c-9", None) is None
    # Both as they were read: both are written.
    s._col("posts").document("x:1").set(POST_NOW)
    assert s.write_documents(both) == []
    assert s.document_at("posts", "x:1", None) == POST_THEN
    assert s.document_at("history", "x:1__1", None) == ENTRY_THEN
