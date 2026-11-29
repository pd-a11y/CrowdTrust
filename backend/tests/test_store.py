"""The store's contract (system design 4.1.4): the same tests run on MemoryStore and, with
CROWDTRUST_TEST_STORE=firestore on the emulator, on FirestoreStore."""

import hashlib
import os
import uuid
from dataclasses import asdict

import pytest

from backend.adapters.memory_store import MemoryStore
from backend.adapters.store import (
    FeedbackRecord,
    PostRecord,
    ReportRecord,
    UserRecord,
    VoteRecord,
    report_key,
)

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
        "k_post": "ab" * 32,
    }
    return PostRecord(**{**base, **extra})


def entry(post_id, seq, cause="votes", chain_status="pending"):
    return {
        "post_id": post_id,
        "seq": seq,
        "at": f"2026-10-1{seq}T12:00:00Z",
        "day": f"2026-10-1{seq}",
        "before": None,
        "after": 50,
        "cause": cause,
        "machine": 50,
        "real_votes": 0,
        "fake_votes": 0,
        "chain_status": chain_status,
        "tx_hash": None,
        "recorded_at": None,
        "batch_id": None,
        "entry_hash": None,
        "prev_hash": None,
    }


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
    store.put_vote(VoteRecord("x:1", "alice", "real", 0.5, "2026-10-13T12:00:00Z"))
    store.put_vote(VoteRecord("x:1", "alice", "fake", 0.5, "2026-10-13T12:01:00Z"))
    store.put_vote(VoteRecord("x:1", "bob", "fake", 0.2, "2026-10-13T12:02:00Z"))
    votes = store.votes_of_post("x:1")
    assert sorted((v.uid, v.choice) for v in votes) == [("alice", "fake"), ("bob", "fake")]
    assert store.get_vote("x:1", "alice").choice == "fake"
    assert [v.post_id for v in store.votes_of_user("bob")] == ["x:1"]


def test_anonymised_votes_keep_the_totals_but_not_the_account(store):
    store.put_vote(VoteRecord("x:1", "alice", "real", 0.5, "2026-10-13T12:00:00Z"))
    store.put_vote(VoteRecord("x:2", "alice", "fake", 0.5, "2026-10-13T12:00:00Z"))
    assert store.anonymise_votes("alice") == 2
    assert store.votes_of_user("alice") == []
    assert store.get_vote("x:1", "alice") is None
    left = store.votes_of_post("x:1")
    assert (
        len(left) == 1 and left[0].uid is None and left[0].anonymised and left[0].choice == "real"
    )


def test_history_comes_back_in_sequence_and_pending_entries_by_cause(store):
    for seq, cause in ((2, "votes"), (1, "first_check"), (3, "fact_check")):
        store.put_history_entry(entry("x:1", seq, cause))
    store.put_history_entry(entry("x:2", 1, "first_check", chain_status="on_chain"))
    assert [e["seq"] for e in store.history_of("x:1")] == [1, 2, 3]
    assert store.get_history_entry("x:1", 2)["cause"] == "votes"
    pending = store.pending_history(("first_check", "fact_check"))
    assert sorted((e["post_id"], e["seq"]) for e in pending) == [("x:1", 1), ("x:1", 3)]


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
    assert store.get_user("alice").right == 2
    store.delete_user("alice")
    assert store.get_user("alice") is None
    check = {
        "check_id": "chk_1",
        "post_id": "x:1",
        "status": "running",
        "progress": {"stage": "reading", "typical_seconds": None},
        "expires_at": "2026-10-20T12:00:00.000000Z",
    }
    store.put_check(check)
    assert store.get_check("chk_1") == check
    store.put_registration(
        "check:x:1",
        {"key": "check:x:1", "run_id": "chk_1", "expires_at": "2026-10-13T12:01:00.500000Z"},
    )
    assert store.get_registration("check:x:1")["expires_at"] == "2026-10-13T12:01:00.500000Z"
    store.delete_registration("check:x:1")
    assert store.get_registration("check:x:1") is None


def test_a_transaction_that_fails_writes_nothing(store):
    def txn(tx):
        tx.put_post(post("x:9"))
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError):
        store.run(txn)
    assert store.get_post("x:9") is None

    def ok(tx):
        assert tx.get_post("x:9") is None
        tx.put_post(post("x:9"))
        return "done"

    assert store.run(ok) == "done"
    assert store.get_post("x:9") is not None


def test_the_days_queries_and_the_chain_documents(store):
    closed = {"closed_day": "2026-10-11", "post_key": "b" * 64, "entry_hash": "1" * 64}
    store.put_history_entry({**entry("x:1", 1, "first_check"), **closed})
    store.put_history_entry({**entry("x:2", 1, "votes"), "closed_day": None, "post_key": "a" * 64})
    store.put_history_entry(
        {**entry("x:3", 1, "votes"), **closed, "post_key": "a" * 64, "entry_hash": "3" * 64}
    )
    assert [e["post_id"] for e in store.history_on_day("2026-10-11", "votes")] == ["x:2", "x:3"]
    assert [e["post_id"] for e in store.history_closed_on("2026-10-11")] == ["x:3", "x:1"]
    assert store.history_closed_on("2026-10-12") == []
    assert store.first_history_day() == "2026-10-11"

    anchor = {
        "day": "2026-10-11",
        "days": ["2026-10-11"],
        "leaves_before": 0,
        "entry_count": 2,
        "merkle_root": "f" * 64,
        "subtree_hashes": ["e" * 64],
        "computed_at": "2026-10-12T00:10:00Z",
        "batch_id": None,
        "tx_hash": None,
        "recorded_at": None,
    }
    store.put_day_anchor(anchor)
    store.put_day_anchor({**anchor, "day": "2026-10-13"})
    assert store.get_day_anchor("2026-10-11") == anchor
    assert store.get_day_anchor("2026-10-12") is None
    assert store.latest_anchor_before("2026-10-13")["day"] == "2026-10-11"
    assert store.latest_anchor_before("2026-10-14")["day"] == "2026-10-13"
    assert store.latest_anchor_before("2026-10-11") is None

    batch = {
        "batch_id": "b_1",
        "kind": "batch",
        "payload": {"kind": "batch", "records": [], "keys": [{"post_id": "x:1", "seq": 1}]},
        "nonce": 0,
        "created_at": "2026-10-11T00:10:00Z",
        "replaced": [],
        "tx_hash": "0xab",
        "raw": "{}",
        "bump": 0,
        "status": "sent",
        "sent_at": "2026-10-11T00:10:01Z",
    }
    store.put_chain_batch(batch)
    store.put_chain_batch({**batch, "batch_id": "b_2", "status": "mined"})
    store.put_chain_batch(
        {**batch, "batch_id": "b_0", "status": "signed", "created_at": "2026-10-11T00:09:00Z"}
    )
    assert store.get_chain_batch("b_1") == batch
    assert [b["batch_id"] for b in store.unfinished_chain_batches()] == ["b_0", "b_1"]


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
    document = {**asdict(alice), "disabled_at": "2026-10-14T12:00:00Z"}
    del document["right"], document["wrong"]
    put_document(store, "users", "alice", document)
    assert store.get_user("alice") == alice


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

    store.run(lambda tx: tx.put_report(report))
    store.run(again)
    assert store.get_report("x:1", "broken_link", "404") == ReportRecord(
        "x:1", "broken_link", "404", 2, "2026-10-12T12:00:00Z", "2026-11-11T12:00:00.000000Z"
    )
    assert store.get_report("x:1", "broken_link", "") is None
    assert store.get_report("x:1", "other", "404") is None
    digest = hashlib.sha256(b"broken_link\n404").hexdigest()
    assert report_key("x:1", "broken_link", "404") == f"x:1__{digest}"
