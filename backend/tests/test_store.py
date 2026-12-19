"""The store's contract (system design 4.1.4): the same tests run on MemoryStore and, with
CROWDTRUST_TEST_STORE=firestore on the emulator, on FirestoreStore."""

import hashlib
import inspect
import json
import os
import pathlib
import uuid
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta

import pytest

from backend.adapters.memory_store import MemoryStore
from backend.adapters.store import (
    ALWAYS,
    AUTHOR_FIELDS,
    POST_PARTS,
    REASON_FIELDS,
    REGISTRATION,
    STORE_ONLY,
    AuthorRecord,
    CacheEntry,
    CheckRecord,
    DayAnchor,
    EntryExists,
    FeedbackRecord,
    HistoryEntry,
    InFlight,
    JobRegistration,
    LeaseLost,
    PostRecord,
    Refused,
    ReportRecord,
    Store,
    Tombstone,
    Transaction,
    UserRecord,
    VoteRecord,
    holds,
    part_from,
    report_key,
)
from backend.api import models
from backend.metrics import Metrics
from backend.service.base import Deps
from backend.service.leases import Leases
from backend.service.scoring import Scoring
from backend.settings import Settings

STORES = ["memory"]
if os.environ.get("CROWDTRUST_TEST_STORE") == "firestore":
    STORES.append("firestore")


@pytest.fixture(params=STORES)
def store(request):
    if request.param == "memory":
        return MemoryStore()
    from backend.adapters.firestore_store import FirestoreStore

    project = os.environ.get("GOOGLE_CLOUD_PROJECT", "demo-crowdtrust")
    return FirestoreStore(project=project, prefix=f"s{uuid.uuid4().hex[:10]}_")


def post(post_id="x:1", **extra):
    base = {
        "post": {
            "post_id": post_id,
            "source": "x",
            "read_via": "oembed",
            "url": "https://x.com/a/status/1",
            "author_handle": "a",
            "posted_at": None,
            "first_checked_at": "2026-10-12T12:00:00Z",
            "text": "Buses are free.",
        },
        "gate": {"status": "pass", "reason": None, "overridden": False},
        "score": {
            "trust_index": 50,
            "band": "uncertain",
            "basis": "blended",
            "blended_index": 50,
            "updated_at": "2026-10-12T12:00:00Z",
            "model_version": "stub-0",
        },
        "crowd": {"n_eff": 0.0, "weight_level": "low"},
        "post_key": "ab" * 32,
    }
    return PostRecord(**{**base, **extra})


def entry(post_id, seq, cause="votes", chain_status="pending"):
    return HistoryEntry(
        post_id=post_id,
        seq=seq,
        at=f"2026-10-1{seq}T12:00:00Z",
        day=f"2026-10-1{seq}",
        before=None,
        after=50,
        cause=cause,
        machine=50,
        real_votes=0,
        fake_votes=0,
        chain_status=chain_status,
    )


def test_a_post_round_trips_with_its_nested_parts(store):
    record = post(items=[{"factor": "content", "effect": 4, "label": "Reads like news."}])
    store.put_post(record)
    assert store.get_post("x:1") == record
    assert store.get_post("x:2") is None
    record.word_explanation = {
        "words": [{"word": "council", "direction": "real", "weight": 1.0}],
        "model_version": "stub-0",
        "text_sha256": hashlib.sha256(b"Buses are free.").hexdigest(),
        "computed_at": "2026-10-12T12:00:00Z",
    }
    store.put_post(record)
    assert store.get_post("x:1").word_explanation == record.word_explanation


def test_the_hash_of_the_text_scored_and_m_unrounded_are_kept_with_the_post(store):
    digest = hashlib.sha256(b"Buses are free.").hexdigest()
    store.put_post(post(text_sha256=digest, m_unrounded=48.3))
    kept = store.get_post("x:1")
    assert (kept.text_sha256, kept.m_unrounded) == (digest, 48.3)
    store.put_post(post("x:2"))
    assert (store.get_post("x:2").text_sha256, store.get_post("x:2").m_unrounded) == (None, None)


def test_one_vote_per_account_per_post_is_the_key(store):
    store.put_vote(VoteRecord("x:1", "alice", "real", 500, "2026-10-13T12:00:00Z"))
    store.put_vote(VoteRecord("x:1", "alice", "fake", 500, "2026-10-13T12:01:00Z"))
    store.put_vote(VoteRecord("x:1", "bob", "fake", 200, "2026-10-13T12:02:00Z"))
    votes = store.votes_of_post("x:1")
    assert sorted((v.uid, v.choice) for v in votes) == [("alice", "fake"), ("bob", "fake")]
    assert store.get_vote("x:1", "alice").choice == "fake"
    assert [v.post_id for v in store.votes_of("bob")] == ["x:1"]


def test_a_vote_rewritten_without_the_account_and_deleted_by_its_key(store):
    """FR-HS-5: a vote without a uid gets a random key; delete_vote removes the account's own
    vote by its key, in or outside a transaction, and deleting one that is gone does nothing."""
    alice = VoteRecord("x:1", "alice", "real", 500, "2026-10-13T12:00:00Z")
    store.put_vote(alice)
    store.put_vote(VoteRecord("x:2", "alice", "fake", 500, "2026-10-13T12:00:00Z"))

    def rewrite(tx):
        vote = tx.get_vote("x:1", "alice")
        tx.put_vote(replace(vote, uid=None, anonymised=True))
        tx.delete_vote("x:1", "alice")

    store.transaction(rewrite)
    store.delete_vote("x:2", "alice")
    store.delete_vote("x:2", "alice")
    assert store.votes_of("alice") == []
    assert store.get_vote("x:1", "alice") is None and store.votes_of_post("x:2") == []
    left = store.votes_of_post("x:1")
    assert left == [replace(alice, uid=None, anonymised=True)]


def test_history_comes_back_in_sequence_and_pending_entries_oldest_first(store):
    """Index chain_status + at (table 4.3): the closed entries waiting for the chain, of every
    cause, oldest `at` first, at most the limit; the count counts them all."""
    for seq, cause in ((2, "votes"), (1, "first_check"), (3, "fact_check")):
        store.append_history(entry("x:1", seq, cause))
    store.append_history(entry("x:2", 1, "first_check", chain_status="on_chain"))
    store.append_history(replace(entry("x:3", 1, "first_check"), at="2026-10-10T12:00:00Z"))
    assert [e.seq for e in store.entries_of("x:1")] == [1, 2, 3]
    assert store.get_entry("x:1", 2).cause == "votes"
    oldest_first = [("x:3", 1), ("x:1", 1), ("x:1", 2), ("x:1", 3)]
    assert [(e.post_id, e.seq) for e in store.pending_entries(10)] == oldest_first
    assert [(e.post_id, e.seq) for e in store.pending_entries(2)] == oldest_first[:2]
    assert store.count_pending() == 4


def test_an_open_entry_is_not_pending(store):
    """C.1: an entry still open (the day's votes) is not read by the chain's query."""
    store.append_history(entry("x:1", 1, "votes", chain_status="open"))
    store.append_history(entry("x:1", 2, "votes", chain_status="pending"))
    assert [e.seq for e in store.pending_entries(10)] == [2]
    assert store.count_pending() == 1


def test_history_is_append_only_and_an_entry_changes_only_by_its_key(store):
    """4.1.4: append_history creates and never overwrites; a transaction whose append finds the
    key taken writes nothing at all; put_entry changes the entry it names."""
    store.append_history(entry("x:1", 1, "votes"))
    with pytest.raises(EntryExists):
        store.append_history(replace(entry("x:1", 1, "votes"), after=70))
    assert store.get_entry("x:1", 1).after == 50

    def both(tx):
        tx.put_post(post("x:1"))
        tx.append_history(replace(entry("x:1", 1, "first_check"), after=90))

    with pytest.raises(EntryExists):
        store.transaction(both)
    assert store.get_post("x:1") is None and store.get_entry("x:1", 1).after == 50

    store.transaction(lambda tx: tx.append_history(entry("x:1", 2, "votes")))
    changed = replace(store.get_entry("x:1", 2), after=55, real_votes=1)
    store.put_entry(changed)
    assert store.get_entry("x:1", 2) == changed and store.get_entry("x:1", 3) is None


def test_the_two_queries_use_the_derived_fields(store):
    store.put_post(post("x:1", needs_votes=True, crowd={"n_eff": 2.0, "weight_level": "low"}))
    store.put_post(post("x:2", needs_votes=True, crowd={"n_eff": 0.5, "weight_level": "low"}))
    store.put_post(post("x:3", needs_votes=False, crowd={"n_eff": 0.0, "weight_level": "low"}))
    assert [r.post["post_id"] for r in store.posts_needing_votes(10)] == ["x:2", "x:1"]
    assert [r.post["post_id"] for r in store.posts_needing_votes(1)] == ["x:2"]
    store.put_post(post("x:4", recheck_active=True, recheck_due="2026-10-13"))
    store.put_post(post("x:5", recheck_active=True, recheck_due="2026-10-15"))
    store.put_post(post("x:6", recheck_active=False, recheck_due="2026-10-10"))
    assert [r.post["post_id"] for r in store.posts_due_for_recheck("2026-10-14", 10)] == ["x:4"]
    assert [r.post["post_id"] for r in store.posts_due_for_recheck("2026-10-16", 10)] == [
        "x:4",
        "x:5",
    ]


def test_users_authors_checks_and_registrations_round_trip(store):
    store.put_user(UserRecord("alice", "a@example.com", None, None, "2026-10-13T12:00:00Z", 2, 1))
    assert store.get_user("alice").r == 2
    # 4.2.2, C.6: a check holds its status and when it started; no result and no progress.
    check = CheckRecord(
        "chk_1", "x:1", "running", "2026-10-13T12:00:00.000000Z", "2026-10-20T12:00:00.000000Z"
    )
    store.put_check(check)
    assert store.get_check("chk_1") == check
    failed = replace(check, status="failed", error={"code": "service_unavailable"})
    store.transaction(lambda tx: tx.put_check(failed))
    assert store.transaction(lambda tx: tx.get_check("chk_1")) == failed
    assert store.get_check("chk_2") is None
    lease = JobRegistration("recheck", "run_1", "2026-10-13T12:15:00.000000Z")
    store.put_job(lease)
    assert store.get_job("recheck") == lease
    assert store.transaction(lambda tx: tx.get_job("recheck")) == lease
    assert store.get_job("chain") is None


def job_document(store, job):
    """A job's registration as it is stored: `checks/running__job:<job>` in Firestore."""
    key = REGISTRATION + "job:" + job
    if isinstance(store, MemoryStore):
        return store.jobs.get(key)
    return get_document(store, "checks", key)


def test_a_jobs_lease_is_never_read_as_a_check(store):
    """C.6: the scheduled jobs' leases are kept with the checks, under REGISTRATION; such a key is
    no check's id, in or outside a transaction. The registration has no expires_at, so the TTL
    of `checks` never removes it (table 4.3)."""
    lease = JobRegistration("recheck", "run_1", "2026-10-13T12:15:00.000000Z")
    store.transaction(lambda tx: tx.put_job(lease))
    assert store.get_check(REGISTRATION + "job:recheck") is None
    assert store.transaction(lambda tx: tx.get_check(REGISTRATION + "job:recheck")) is None
    assert store.get_job("recheck") == lease
    document = job_document(store, "recheck")
    assert "expires_at" not in document and document["run_id"] == "run_1"


FLIGHT = InFlight(
    batch_id="b_1",
    kind="entries",
    nonce=7,
    tx_hash="0xab",
    replaced=["0xaa"],
    raw="0x01",
    bump=1,
    status="sent",
    signed_at="2026-10-11T00:10:00Z",
    sent_at="2026-10-11T00:10:01Z",
    entries=[{"post_id": "x:1", "seq": 1}],
    records=[{"post_key": "a" * 64, "trust_index": 50}],
)


def leases(store, clock):
    deps = Deps(Settings(firebase_project_id="test"), store, None, None, clock, Metrics(), None)
    return Leases(deps)


def test_the_transaction_in_flight_stays_through_claim_and_release(store):
    """Table 4.3: the chain jobs' registration keeps its transaction in flight from one run to
    the next; claiming and releasing change only the lease, and only the run that holds it."""
    now = datetime(2026, 10, 11, 0, 10, tzinfo=UTC)
    jobs = leases(store, lambda: now)
    store.put_job(JobRegistration("chain", in_flight=asdict(FLIGHT)))
    run_id, running = jobs.claim("chain", 900)
    assert running is None and store.get_job("chain").flight() == FLIGHT
    assert jobs.claim("chain", 900) == (run_id, run_id)  # a second trigger: already running
    held = store.transaction(lambda tx: jobs.holds(tx, "chain", run_id))
    assert held.run_id == run_id and held.lease_until == "2026-10-11T00:25:00.000000Z"
    jobs.release("chain", "run_other")
    assert store.get_job("chain").run_id == run_id
    jobs.release("chain", run_id)
    after = store.get_job("chain")
    assert (after.run_id, after.lease_until, after.flight()) == (None, None, FLIGHT)
    with pytest.raises(LeaseLost):
        store.transaction(lambda tx: jobs.holds(tx, "chain", run_id))


def test_a_lease_that_ended_or_was_taken_over_is_lost(store):
    """C.7: a run checks its lease before each step; another run_id, or a lease past its end,
    is LeaseLost."""
    store.put_job(JobRegistration("chain", "run_2", "2026-10-11T00:25:00.000000Z"))

    def check(job, run_id, now):
        return store.transaction(lambda tx: holds(tx, job, run_id, now))

    assert check("chain", "run_2", "2026-10-11T00:24:59.000000Z").run_id == "run_2"
    for job, run_id, now in (
        ("chain", "run_1", "2026-10-11T00:20:00.000000Z"),
        ("chain", "run_2", "2026-10-11T00:25:00.000000Z"),
        ("recheck", "run_2", "2026-10-11T00:20:00.000000Z"),
    ):
        with pytest.raises(LeaseLost):
            check(job, run_id, now)


def test_a_post_with_only_its_registration_has_no_result_and_no_query_finds_it(store):
    """4.2.2, C.6: a post's document is made when its first check registers; until that check
    closes with a result it holds the post's id, the pointer and the failure count, and neither
    query selects it."""
    store.put_post(
        PostRecord(
            post={"post_id": "x:7"},
            running_check_id="chk_7",
            check_failures=2,
            failed_model_version="model-1",
        )
    )
    record = store.get_post("x:7")
    assert record.post == {"post_id": "x:7"} and record.gate is None and record.score is None
    assert (record.running_check_id, record.check_failures) == ("chk_7", 2)
    assert record.failed_model_version == "model-1"
    assert store.posts_needing_votes(10) == []
    assert store.posts_due_for_recheck("2026-10-14", 10) == []


def test_a_tombstone_replaces_the_record_with_two_fields(store):
    """4.1.7, C.2: the tombstone takes the record's place at users/{uid}; the stored document
    holds only deleted_at and expires_at (a Timestamp in Firestore, for the TTL), and get_user
    returns it as a Tombstone, in and outside a transaction."""
    store.put_user(
        UserRecord("alice", "a@example.com", "Alice", None, "2026-10-13T12:00:00Z", 2, 1)
    )
    tombstone = Tombstone("alice", "2026-10-14T12:00:00Z", "2026-10-15T12:00:00.000000Z")
    store.put_tombstone(tombstone)
    assert store.get_user("alice") == tombstone
    assert set(get_document(store, "users", "alice")) == {"deleted_at", "expires_at"}
    assert store.transaction(lambda tx: tx.get_user("alice")) == tombstone
    # Written in a transaction, over no record at all.
    bob = Tombstone("bob", "2026-10-14T12:00:00Z", "2026-10-15T12:00:00.000000Z")
    store.transaction(lambda tx: tx.put_tombstone(bob))
    assert store.get_user("bob") == bob and store.get_user("carol") is None


def test_a_transaction_that_fails_writes_nothing(store):
    def txn(tx):
        tx.put_post(post("x:9"))
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError):
        store.transaction(txn)
    assert store.get_post("x:9") is None

    def ok(tx):
        assert tx.get_post("x:9") is None
        tx.put_post(post("x:9"))
        return "done"

    assert store.transaction(ok) == "done"
    assert store.get_post("x:9") is not None


def test_the_days_queries_and_the_anchors(store):
    """A day's leaves are its closed entries by their `day`, in (post_key, seq) order; an open
    entry of the day is left out (4.1.8). An anchor without a transaction is unrecorded."""
    closed = {"day": "2026-10-11", "post_key": "b" * 64, "entry_hash": "1" * 64}
    store.append_history(replace(entry("x:1", 1, "first_check"), **closed))
    store.append_history(
        replace(entry("x:2", 1, "votes", "open"), day="2026-10-11", post_key="a" * 64)
    )
    store.append_history(
        replace(
            entry("x:3", 1, "votes"), **{**closed, "post_key": "a" * 64, "entry_hash": "3" * 64}
        )
    )
    store.append_history(replace(entry("x:4", 2, "first_check"), entry_hash="4" * 64))
    assert [e.post_id for e in store.history_on_day("2026-10-11", "votes")] == ["x:2", "x:3"]
    assert [e.post_id for e in store.history_closed_on("2026-10-11")] == ["x:3", "x:1"]
    assert store.history_closed_on("2026-10-12") == [store.get_entry("x:4", 2)]
    assert store.history_closed_on("2026-10-13") == []
    assert store.first_history_day() == "2026-10-11"

    anchor = DayAnchor(day="2026-10-11", entry_count=2, merkle_root="f" * 64)
    store.put_anchor(anchor)
    store.put_anchor(replace(anchor, day="2026-10-13"))
    store.put_anchor(replace(anchor, day="2026-10-12", tx_hash="0xab"))
    assert store.get_anchor("2026-10-11") == anchor
    assert store.get_anchor("2026-10-14") is None
    assert store.latest_anchor_before("2026-10-13").day == "2026-10-12"
    assert store.latest_anchor_before("2026-10-14").day == "2026-10-13"
    assert store.latest_anchor_before("2026-10-11") is None
    assert [a.day for a in store.unrecorded_anchors()] == ["2026-10-11", "2026-10-13"]


def test_an_older_anchor_and_entry_still_read(store):
    """4.1.4: an anchor written with `days`, `computed_at` and `batch_id`, and with the
    `leaves_before` and `subtree_hashes` of the log that one tree a day replaced (figure 4.13),
    and an entry with `closed_day`, read without them."""
    old = {
        "day": "2026-10-11",
        "days": ["2026-10-11"],
        "leaves_before": 0,
        "entry_count": 1,
        "merkle_root": "f" * 64,
        "subtree_hashes": ["f" * 64],
        "computed_at": "2026-10-12T00:10:00Z",
        "batch_id": None,
        "tx_hash": None,
        "recorded_at": None,
    }
    put_document(store, "day_anchors", "2026-10-11", old)
    assert store.get_anchor("2026-10-11") == DayAnchor("2026-10-11", 1, "f" * 64)
    closed = replace(entry("x:1", 1), entry_hash="1" * 64)
    put_document(store, "history", "x:1__1", {**asdict(closed), "closed_day": "2026-10-11"})
    assert store.get_entry("x:1", 1) == closed


def test_a_posts_pseudonym_is_kept_in_its_document_and_none_is_made_on_reading(store):
    """4.1.8.5: the pseudonym is a field of the post document. A document stored without it, as
    before it was kept there, reads "" and not a key made on reading, so no entry of that post
    is ever closed under a pseudonym the post never had."""
    store.put_post(post(post_key="cd" * 32))
    assert store.get_post("x:1").post_key == "cd" * 32
    older = asdict(post("x:2"))
    del older["post_key"]
    put_document(store, "posts", "x:2", {**older, "k_post": "ef" * 32})
    record = store.get_post("x:2")
    assert record.post_key == "" and not hasattr(record, "k_post")
    assert record.post == post("x:2").post


def test_an_entry_keeps_the_parameters_version_of_its_blend(store):
    """4.1.4.7: the version of the parameters behind an entry's score is stored with the entry;
    the day's open votes entry, written again at each vote merged into it, keeps the version of
    the last write; an entry stored before the version was kept reads None."""
    first = replace(entry("x:1", 1, "first_check"), params_version="params-1", entry_hash="1" * 64)
    store.append_history(first)
    opened = replace(entry("x:1", 2, "votes", "open"), params_version="params-1")
    store.append_history(opened)
    store.put_entry(replace(opened, after=55, real_votes=1, params_version="params-2"))
    assert store.get_entry("x:1", 1) == first
    assert [e.params_version for e in store.entries_of("x:1")] == ["params-1", "params-2"]
    older = asdict(replace(entry("x:2", 1, "first_check"), entry_hash="2" * 64))
    del older["params_version"]
    put_document(store, "history", "x:2__1", older)
    assert store.get_entry("x:2", 1).params_version is None


def put_document(store, collection, key, data):
    """A document as an older or a newer version of the service may have written it."""
    if isinstance(store, MemoryStore):
        getattr(store, collection)[key] = data
    else:
        store._col(collection).document(key).set(data)


def test_a_document_with_unknown_or_missing_fields_still_reads(store):
    """4.1.4: the database is not migrated; reading drops the fields a record does not know and
    defaults the ones a document lacks."""
    document = asdict(post())
    del document["word_explanation"], document["history_seq"]
    document["reasons_status"] = "ready"
    document["helpful"] = {"helpful": 1, "not_helpful": 0}
    put_document(store, "posts", "x:1", document)
    record = store.get_post("x:1")
    assert record.word_explanation is None and record.history_seq == 0
    assert record.post == post().post and not hasattr(record, "reasons_status")
    alice = UserRecord("alice", "a@example.com", None, None, "2026-10-13T12:00:00Z")
    # A field the record does not know (disabled_at is one of its own since table 4.3's voiding).
    document = {**asdict(alice), "nickname": "al"}
    del document["r"], document["s"], document["disabled_at"]
    put_document(store, "users", "alice", document)
    assert store.get_user("alice") == alice


def test_the_objects_inside_a_post_are_read_like_the_record(store):
    """4.1.4: a key a newer version wrote inside the score, the post, the author's record or a
    reason is dropped, so a revision that was rolled back still answers; the fields this version
    wrote stay."""
    author = {"handle": "a", "reputation": 0.5, "true_count": 1, "false_count": 0}
    machine = {"m": 60, "c": 61, "s": None, "author": author, "website_rating": None}
    item = {"factor": "content", "effect": 10, "label": "The wording is calm."}
    written = post(machine=machine, items=[item])
    document = asdict(written)
    document["score"]["confidence"] = 0.9
    document["post"]["language"] = "en"
    document["machine"]["author"]["badge"] = "verified"
    document["items"][0]["weight"] = 0.3
    put_document(store, "posts", "x:1", document)
    record = store.get_post("x:1")
    assert record.score == written.score and record.post == written.post
    assert record.machine == machine and record.items == [item]
    # A post the gate stopped has no machine, score or crowd: they stay None.
    stopped = asdict(PostRecord(post=written.post, gate=written.gate))
    put_document(store, "posts", "x:2", stopped)
    record = store.get_post("x:2")
    assert (record.machine, record.score, record.crowd, record.fact_check) == (None,) * 4


def test_a_field_added_later_reads_with_its_default_and_one_always_written_is_not_invented():
    fields = {"trust_index": ALWAYS, "note": None}
    assert part_from(fields, {"trust_index": 50, "other": 1}) == {"trust_index": 50, "note": None}
    assert part_from(fields, {"note": "kept"}) == {"note": "kept"}
    assert part_from(fields, None) is None


def test_the_objects_listed_for_a_post_are_the_ones_the_api_shows_and_the_score_writer_keeps():
    """POST_PARTS must list every field of the objects a result shows as they are stored, or a
    read would drop one: the contract's Post, Gate, Machine, FactCheck and Score, the author and a
    reason; and the crowd's numbers as the score writer keeps them. The one exception is named:
    the fact-check's claim_hash, which the store keeps and the API never returns (STORE_ONLY)."""
    shown = {
        "post": models.Post,
        "gate": models.Gate,
        "machine": models.Machine,
        "fact_check": models.FactCheck,
        "score": models.Score,
    }
    assert STORE_ONLY == {"fact_check": {"claim_hash"}}
    for name, model in shown.items():
        kept = set(POST_PARTS[name]) - STORE_ONLY.get(name, set())
        assert kept == set(model.model_fields), name
        assert not STORE_ONLY.get(name, set()) & set(model.model_fields), name
    assert set(AUTHOR_FIELDS) == set(models.AuthorRecord.model_fields)
    assert set(REASON_FIELDS) == set(models.ReasonItem.model_fields)
    blend = {"weight_level": "low", "low_weight_reason": None, "weight": 0, "real_share": 50}
    kept = Scoring.crowd({**blend, "n_eff": 0}, 50, 50, 0, 0, 0, 0)
    assert set(POST_PARTS["crowd"]) == set(kept)


def test_one_feedback_answer_per_post_and_participant_replaced_by_the_next(store):
    store.put_feedback(FeedbackRecord("x:1", "P07", True, "2026-10-12T12:00:00Z"))
    store.put_feedback(FeedbackRecord("x:1", "P07", False, "2026-10-12T12:05:00Z"))
    store.put_feedback(FeedbackRecord("x:1", "P08", True, "2026-10-12T12:06:00Z"))
    assert store.get_feedback("x:1", "P07") == FeedbackRecord(
        "x:1", "P07", False, "2026-10-12T12:05:00Z"
    )
    assert store.get_feedback("x:1", "P08").helpful is True
    assert store.get_feedback("x:2", "P07") is None


def test_a_report_is_keyed_by_post_and_digest_and_keeps_its_expiry(store):
    report = ReportRecord(
        "x:1", "broken_link", "404", 1, "2026-10-12T12:00:00Z", "2026-11-11T12:00:00.000000Z"
    )

    def again(tx):
        kept = tx.get_report("x:1", "broken_link", "404")
        kept.count += 1
        tx.put_report(kept)

    store.transaction(lambda tx: tx.put_report(report))
    store.transaction(again)
    assert store.get_report("x:1", "broken_link", "404") == ReportRecord(
        "x:1", "broken_link", "404", 2, "2026-10-12T12:00:00Z", "2026-11-11T12:00:00.000000Z"
    )
    assert store.get_report("x:1", "broken_link", "") is None
    assert store.get_report("x:1", "other", "404") is None
    digest = hashlib.sha256(b"broken_link\n404").hexdigest()
    assert report_key("x:1", "broken_link", "404") == f"x:1__{digest}"


def test_every_stored_report_is_read_back(store):
    first = ReportRecord(
        "x:1", "broken_link", "404", 2, "2026-10-12T04:00:00Z", "2026-11-11T04:00:00.000000Z"
    )
    second = ReportRecord(
        "x:2", "other", "", 1, "2026-10-13T04:00:00.5Z", "2026-11-12T04:00:00.000000Z"
    )
    assert store.all_reports() == []
    for report in (first, second):
        store.put_report(report)
    assert sorted(store.all_reports(), key=lambda r: r.post_id) == [first, second]


def protocol_methods(protocol) -> dict[str, list[str]]:
    """The methods a Protocol declares, with their parameter names (without self)."""
    names = {}
    for cls in protocol.__mro__:
        if cls is object or not getattr(cls, "_is_protocol", False):
            continue
        for name, value in vars(cls).items():
            if callable(value) and not name.startswith("_") and name not in names:
                names[name] = list(inspect.signature(value).parameters)[1:]
    return names


def test_both_stores_have_every_method_of_the_interface_with_its_parameters():
    """Figure 4.5: MemoryStore and FirestoreStore implement Store, and FirestoreStore's transaction
    implements Transaction, method by method and parameter by parameter."""
    from backend.adapters.firestore_store import FirestoreStore, _Access

    for implementation, protocol in (
        (MemoryStore, Store),
        (FirestoreStore, Store),
        (_Access, Transaction),
    ):
        for name, parameters in protocol_methods(protocol).items():
            method = getattr(implementation, name, None)
            assert callable(method), f"{implementation.__name__} has no {name}"
            assert list(inspect.signature(method).parameters)[1:] == parameters, (
                f"{implementation.__name__}.{name}"
            )


def get_document(store, collection, key):
    """A document as it is stored, without the record around it."""
    if isinstance(store, MemoryStore):
        return getattr(store, collection).get(key)
    snapshot = store._col(collection).document(key).get()
    return snapshot.to_dict() if snapshot.exists else None


# 18:00:30 in Kuala Lumpur: 30 s to the end of the minute, 21,570 s to the end of the day.
NOON = datetime(2026, 11, 7, 10, 0, 30, tzinfo=UTC)


def test_hit_counts_a_key_by_the_clock_minute_and_the_malaysian_day(store):
    """4.1.7, C.2: one document per key with both windows; a refusal says which window and how
    long until it ends, and writes nothing; a new window starts again."""
    for _ in range(3):
        assert store.hit("votes__alice", 3, 5, NOON) is None
    kept = get_document(store, "rate_limits", "votes__alice")
    assert (kept["minute_count"], kept["day_count"], kept["day_start"]) == (3, 3, "2026-11-07")
    minute_end = NOON + timedelta(seconds=30)
    refused = store.hit("votes__alice", 3, 5, NOON + timedelta(seconds=10))
    assert refused == Refused("minute", 20, minute_end)
    assert get_document(store, "rate_limits", "votes__alice") == kept
    # The next clock minute starts again; the day goes on counting.
    later = NOON + timedelta(seconds=30)
    assert store.hit("votes__alice", 3, 5, later) is None
    assert store.hit("votes__alice", 3, 5, later) is None
    midnight = datetime(2026, 11, 7, 16, 0, tzinfo=UTC)  # 00:00 in Kuala Lumpur
    assert store.hit("votes__alice", 3, 5, later) == Refused("day", 21540, midnight)
    kept = get_document(store, "rate_limits", "votes__alice")
    assert (kept["minute_count"], kept["day_count"]) == (2, 5)
    expires = kept["expires_at"]
    if not isinstance(expires, str):
        expires = expires.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    assert expires == "2026-11-07T16:00:00.000000Z"
    # 00:00 in Kuala Lumpur: a new day.
    assert store.hit("votes__alice", 3, 5, datetime(2026, 11, 7, 16, 0, tzinfo=UTC)) is None
    assert get_document(store, "rate_limits", "votes__alice")["day_count"] == 1
    # Another key counts on its own.
    assert store.hit("votes__bob", 3, 5, later) is None


def test_hit_without_a_daily_limit_counts_by_the_minute_only(store):
    for minute in range(4):
        moment = NOON + timedelta(minutes=minute)
        assert store.hit("feedback__alice", 2, None, moment) is None
        assert store.hit("feedback__alice", 2, None, moment) is None
        minute_end = moment + timedelta(seconds=30)
        assert store.hit("feedback__alice", 2, None, moment) == Refused("minute", 30, minute_end)
    assert get_document(store, "rate_limits", "feedback__alice")["day_count"] == 8


def rate_limit_keys(store, keys):
    """Which of `keys` have a record."""
    return [key for key in keys if get_document(store, "rate_limits", key) is not None]


def test_the_expired_rate_limits_are_deleted_oldest_first_up_to_the_limit(store):
    """UC-15: the records whose expiry, the end of the Malaysian day they counted, is earlier than
    the moment asked are deleted, oldest first, the limit capping them, whatever their key."""
    keys = ["checks__a", "votes__b", "reports__c", "checks__d"]
    for days_ago, key in zip((3, 1, 2, 0), keys, strict=True):
        assert store.hit(key, 10, None, NOON - timedelta(days=days_ago)) is None
    # NOON's day ends at 16:00 UTC: before it, every record but checks__d has expired.
    midnight = datetime(2026, 11, 7, 16, 0, tzinfo=UTC)
    assert store.delete_expired_rate_limits(midnight, 2) == 2
    assert rate_limit_keys(store, keys) == ["votes__b", "checks__d"]
    assert store.delete_expired_rate_limits(midnight, 10) == 1
    # The moment itself is not earlier than checks__d's expiry, so it stays; a moment later goes.
    assert rate_limit_keys(store, keys) == ["checks__d"]
    assert store.delete_expired_rate_limits(midnight + timedelta(microseconds=1), 10) == 1
    assert store.delete_expired_rate_limits(midnight + timedelta(days=1), 10) == 0
    assert rate_limit_keys(store, keys) == []


def test_an_expired_record_counted_again_before_its_deletion_stays(store, monkeypatch):
    """Between the review's query and its delete, the same address sends a request and its record
    is written again: a counter in use is not deleted. Only Firestore has that moment; the memory
    store finds and deletes under one lock."""
    if isinstance(store, MemoryStore):
        pytest.skip("the memory store finds and deletes under one lock")
    for key in ("checks__a", "checks__b"):
        assert store.hit(key, 10, None, NOON - timedelta(days=40)) is None
    stream = store._stream

    def counted_again_after_the_query(query):
        found = stream(query)
        assert store.hit("checks__a", 10, None, NOON) is None
        return found

    monkeypatch.setattr(store, "_stream", counted_again_after_the_query)
    assert store.delete_expired_rate_limits(NOON - timedelta(days=31), 10) == 1
    monkeypatch.setattr(store, "_stream", stream)
    assert rate_limit_keys(store, ["checks__a", "checks__b"]) == ["checks__a"]
    assert get_document(store, "rate_limits", "checks__a")["day_count"] == 1


def test_the_fact_check_cache_is_read_and_written_by_the_claims_hash(store):
    """Figure 4.3, FR-FC-4: factcheck_cache/{claim_hash}, with a TTL on expires_at."""
    entry = CacheEntry(
        claim_hash="c" * 64,
        query_text="city buses free on weekends",
        results=[{"publisher": "Example Check", "rating_text": "False", "review_url": None}],
        fetched_at="2026-11-07T10:00:00Z",
        expires_at="2026-11-14T10:00:00.000000Z",
    )
    assert store.get_cache("c" * 64) is None
    store.put_cache(entry)
    assert store.get_cache("c" * 64) == entry
    store.transaction(lambda tx: tx.put_cache(replace(entry, results=[])))
    assert store.transaction(lambda tx: tx.get_cache("c" * 64)).results == []


def test_the_store_is_the_fact_check_modules_cache():
    """pipeline/interfaces.FactCheckCache is the store's two methods, nothing else."""
    from backend.adapters.firestore_store import FirestoreStore
    from backend.pipeline.interfaces import FactCheckCache

    for implementation in (MemoryStore, FirestoreStore):
        for name, parameters in protocol_methods(FactCheckCache).items():
            method = getattr(implementation, name)
            assert list(inspect.signature(method).parameters)[1:] == parameters


def test_the_recheck_takes_due_posts_with_votes_first(store):
    """FR-FC-5, C.1: with more posts due than one run takes, those with votes come first."""
    store.put_post(post("x:1", recheck_active=True, recheck_due="2026-10-12"))
    store.put_post(post("x:2", recheck_active=True, recheck_due="2026-10-13", has_votes=True))
    store.put_post(post("x:3", recheck_active=True, recheck_due="2026-10-11", has_votes=True))
    store.put_post(post("x:4", recheck_active=True, recheck_due="2026-10-20", has_votes=True))
    store.put_post(post("x:5", recheck_active=False, recheck_due="2026-10-10", has_votes=True))
    ids = [r.post["post_id"] for r in store.posts_due_for_recheck("2026-10-14", 10)]
    assert ids == ["x:3", "x:2", "x:1"]
    assert [r.post["post_id"] for r in store.posts_due_for_recheck("2026-10-14", 2)] == [
        "x:3",
        "x:2",
    ]


def test_a_page_of_posts_with_votes_not_yet_due_does_not_hide_a_due_one_without(store):
    """The query has no range: a page of posts with votes ends at the first one not yet due, and
    the posts without votes fill the rest of the run."""
    for n in range(3):
        later = {"recheck_active": True, "recheck_due": "2026-10-20", "has_votes": True}
        store.put_post(post(f"x:{n}", **later))
    store.put_post(post("x:9", recheck_active=True, recheck_due="2026-10-12"))
    assert [r.post["post_id"] for r in store.posts_due_for_recheck("2026-10-14", 3)] == ["x:9"]


def test_votes_come_back_ordered_by_when_they_were_cast(store):
    """Indexes uid + cast_at and post_id + cast_at: an account's votes newest first, a post's
    earliest first."""
    store.put_vote(VoteRecord("x:2", "alice", "real", 500, "2026-10-13T12:05:00Z"))
    store.put_vote(VoteRecord("x:1", "alice", "real", 500, "2026-10-13T12:00:00Z"))
    store.put_vote(VoteRecord("x:3", "alice", "fake", 500, "2026-10-13T12:09:00Z"))
    store.put_vote(VoteRecord("x:1", "bob", "fake", 200, "2026-10-12T12:00:00Z"))
    assert [v.post_id for v in store.votes_of("alice")] == ["x:3", "x:2", "x:1"]
    assert [v.uid for v in store.votes_of_post("x:1")] == ["bob", "alice"]
    # The same query inside a transaction, before its writes (4.2.2: the settlement's reads).
    assert [v.uid for v in store.transaction(lambda tx: tx.votes_of_post("x:1"))] == [
        "bob",
        "alice",
    ]


def test_a_votes_result_and_a_posts_settled_verdict_round_trip(store):
    """Table 4.3: votes.settled and posts.settled_fact_check, None until a verdict is settled."""
    store.put_vote(VoteRecord("x:1", "alice", "fake", 500, "2026-10-13T12:00:00Z", settled="right"))
    store.put_post(post("x:1", settled_fact_check="c" * 64))
    assert store.get_vote("x:1", "alice").settled == "right"
    assert store.get_post("x:1").settled_fact_check == "c" * 64
    store.put_vote(VoteRecord("x:1", "bob", "real", 500, "2026-10-13T12:01:00Z"))
    store.put_post(post("x:2"))
    assert store.get_vote("x:1", "bob").settled is None
    assert store.get_post("x:2").settled_fact_check is None


def test_the_index_file_holds_the_composite_indexes_the_queries_use():
    """backend/firestore/firestore.indexes.json: one composite index per query that filters or
    orders on more than one field (table 4.3), and no other."""
    path = pathlib.Path(__file__).parents[1] / "firestore" / "firestore.indexes.json"
    indexes = json.loads(path.read_text(encoding="utf-8"))["indexes"]
    found = {
        (i["collectionGroup"], tuple((f["fieldPath"], f["order"]) for f in i["fields"]))
        for i in indexes
    }
    up, down = "ASCENDING", "DESCENDING"
    assert found == {
        # posts_needing_votes
        ("posts", (("needs_votes", up), ("crowd.n_eff", up), ("post.first_checked_at", up))),
        # posts_due_for_recheck
        ("posts", (("recheck_active", up), ("has_votes", up), ("recheck_due", up))),
        # entries_of
        ("history", (("post_id", up), ("seq", up))),
        # pending_entries
        ("history", (("chain_status", up), ("at", up))),
        # history_on_day
        ("history", (("day", up), ("cause", up))),
        # votes_of_post
        ("votes", (("post_id", up), ("cast_at", up))),
        # votes_of
        ("votes", (("uid", up), ("cast_at", down))),
    }
    assert len(indexes) == len(found)


# ---- removing a post or an author (table 4.4, C.3, UC-12)


def closing(entry):
    """A stand-in for the chain recorder's close: a fixed hash, so the test can find it."""
    entry.entry_hash = "c" * 64
    entry.chain_status = "pending"
    return entry


def history_documents(store) -> dict[str, dict]:
    """Every document of `history` by its key, as stored."""
    if isinstance(store, MemoryStore):
        return dict(store.history)
    return {d.id: d.to_dict() for d in store._col("history").stream()}


def erasable(store):
    """x:1 with a closed first entry, an open votes entry of the same day and two votes, one of
    them anonymised; x:2 beside it, which the erasure must not touch."""
    store.put_post(post("x:1"))
    store.put_post(post("x:2", post={**post().post, "post_id": "x:2"}))
    day = {"day": "2026-10-11", "post_key": "b" * 64}
    store.append_history(replace(entry("x:1", 1, "first_check"), **day, entry_hash="1" * 64))
    store.append_history(replace(entry("x:1", 2, "votes", "open"), **day))
    store.append_history(replace(entry("x:2", 1, "first_check"), **day, entry_hash="2" * 64))
    store.put_vote(VoteRecord("x:1", "alice", "real", 500, "2026-10-11T12:00:00Z"))
    store.put_vote(VoteRecord("x:1", None, "fake", 500, "2026-10-11T12:01:00Z", anonymised=True))
    store.put_vote(VoteRecord("x:2", "alice", "real", 500, "2026-10-11T12:02:00Z"))


def test_erasing_a_post_leaves_five_field_tombstones_under_random_keys(store):
    """C.3: each entry becomes {day, post_key, seq, entry_hash, erased} under 32 random hex
    characters, the open one closed first; the post, with its post_key, and its votes are gone;
    the other post keeps everything."""
    erasable(store)
    leaves_before = [(e.post_key, e.seq) for e in store.history_closed_on("2026-10-11")]
    assert store.erase_post("x:1", closing) == 2
    assert store.get_post("x:1") is None and store.votes_of_post("x:1") == []
    assert store.entries_of("x:1") == [] and store.get_entry("x:1", 1) is None
    tombstones = {k: d for k, d in history_documents(store).items() if d.get("erased")}
    assert len(tombstones) == 2
    for key, document in tombstones.items():
        assert len(key) == 32 and int(key, 16) >= 0 and "x:1" not in key
        assert set(document) == {"day", "post_key", "seq", "entry_hash", "erased"}
        assert document["erased"] is True and document["post_key"] == "b" * 64
    assert sorted(d["entry_hash"] for d in tombstones.values()) == ["1" * 64, "c" * 64]
    # The day's leaves: the same places, the open entry's now among them as it closed.
    leaves = store.history_closed_on("2026-10-11")
    assert [(e.post_key, e.seq) for e in leaves] == [("b" * 64, 1), ("b" * 64, 1), ("b" * 64, 2)]
    assert leaves_before == [("b" * 64, 1), ("b" * 64, 1)]
    assert [type(e).__name__ for e in leaves].count("ErasedEntry") == 2
    assert store.get_post("x:2") is not None and len(store.votes_of_post("x:2")) == 1
    assert [e.seq for e in store.entries_of("x:2")] == [1]


def test_erasing_a_post_that_does_not_exist_writes_nothing(store):
    erasable(store)
    before = history_documents(store)
    assert store.erase_post("x:9", closing) is None
    assert history_documents(store) == before


def test_an_erasure_that_does_not_fit_in_one_transaction_writes_nothing(store, monkeypatch):
    """Firestore's limit on one transaction's writes: 2E + V + 1. Lowered here, so the test
    needs no hundreds of entries."""
    import backend.adapters.store as module

    erasable(store)
    assert module.erasure_writes(2, 2) == 7
    monkeypatch.setattr(module, "TRANSACTION_WRITES", 6)
    before = history_documents(store)
    with pytest.raises(module.TooManyWrites) as refused:
        store.erase_post("x:1", closing)
    assert (refused.value.post_id, refused.value.writes) == ("x:1", 7)
    assert history_documents(store) == before
    assert store.get_post("x:1") is not None and len(store.votes_of_post("x:1")) == 2


def test_no_entry_query_returns_a_tombstone_and_the_first_day_counts_them(store):
    """C.3: entries_of, history_on_day, pending_entries, count_pending and get_entry read entries
    only; first_history_day still finds the tombstones' day."""
    erasable(store)
    store.erase_post("x:1", closing)
    store.erase_post("x:2", closing)
    assert store.history_on_day("2026-10-11", "votes") == []
    assert store.history_on_day("2026-10-11", "first_check") == []
    assert store.pending_entries(10) == [] and store.count_pending() == 0
    assert store.entries_of("x:2") == []
    assert store.first_history_day() == "2026-10-11"
    assert len(store.history_closed_on("2026-10-11")) == 3


def test_an_authors_tombstone_keeps_the_handle_and_the_mark(store):
    """Table 4.4: authors/{handle} becomes exactly {handle, removed}, in and outside a
    transaction; it reads as a removed author with zero counts."""
    store.put_author(AuthorRecord("a", 3, 1, 2, 1))
    store.put_author_tombstone("a")
    assert get_document(store, "authors", "a") == {"handle": "a", "removed": True}
    assert store.get_author("a") == AuthorRecord("a", removed=True)
    store.transaction(lambda tx: tx.put_author_tombstone("b"))
    assert get_document(store, "authors", "b") == {"handle": "b", "removed": True}
    assert store.get_author("b").removed is True


def test_the_posts_of_an_author_by_their_handle(store):
    store.put_post(post("x:3"))
    store.put_post(post("x:1"))
    store.put_post(post("x:2", post={**post().post, "post_id": "x:2", "author_handle": "b"}))
    # A post with only its registration has no author yet.
    store.put_post(PostRecord(post={"post_id": "x:4"}))
    assert store.posts_of_author("a") == ["x:1", "x:3"]
    assert store.posts_of_author("b") == ["x:2"] and store.posts_of_author("c") == []
