"""UC-10 and system design 4.1.8 through the API, with the fake chain: entries close and chain
their hashes, one transaction a run goes out and comes back as on_chain after two confirmations, a
failure leaves entries pending, a stuck transaction is replaced, the daily task anchors the log,
and the outsider's four steps pass on complete data and fail on tampered data (4.3, item six and
UC-13). The fake chain mines a block on `mine()`; a test that wants confirmations mines twice."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.adapters.chain import FakeChain
from backend.adapters.memory_store import MemoryStore
from backend.main import create_app
from backend.pipeline.audit import (
    ZERO,
    audit_fields,
    consistency_proof,
    entry_hash,
    leaf_hash,
    merkle_root,
    verify_consistency,
)
from backend.pipeline.pipeline import Pipeline
from backend.pipeline.verify import Finding, check_days, check_history, collect_days, late, passed
from backend.settings import Settings

from .conftest import (
    FakeScheduler,
    FakeVerifier,
    ReadingStub,
    agree,
    auth,
    make_store,
    settled,
)
from .test_robustness import FOUND_FALSE, FakeFactChecks

BUSES = "https://x.com/sample_city_news/status/1845000000000000000"
SCHED = {"Authorization": "Bearer sched-ok"}
START = datetime(2026, 11, 7, 10, 0, tzinfo=UTC)  # 18:00 in Kuala Lumpur, day 2026-11-07
DAY_1, DAY_2 = "2026-11-07", "2026-11-08"


class Clock:
    def __init__(self, now=START):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **delta):
        self.now += timedelta(**delta)


def make(chain=None, clock=None, store=None, facts=None, sleep=None, **overrides):
    """Batches of two, so three entries take two runs. A run does not wait for its receipt
    unless a test sets `chain_receipt_wait_s` (and hands in a `sleep` that mines)."""
    overrides.setdefault("chain_receipt_wait_s", 0)
    settings = Settings(firebase_project_id="test", chain_batch_size=2, **overrides)
    app = create_app(
        settings,
        FakeVerifier(),
        store=store or make_store(),
        pipeline=Pipeline(reader=ReadingStub(), fact_checks=facts or FakeFactChecks()),
        scheduler=FakeScheduler(),
        clock=clock or Clock(),
        chain=chain or FakeChain(),
        sleep=sleep or (lambda seconds: None),
    )
    # Votes weigh 0.5, not the new-account cap, as the expected scores and hashes assume.
    return settled(agree(TestClient(app)))


def run(client, job, **query):
    params = "&".join(f"{k}={v}" for k, v in query.items())
    response = client.post(
        f"/internal/chain/{job}" + (f"?{params}" if params else ""), headers=SCHED
    )
    assert response.status_code == 200, response.text
    return response.json()


def history(client, post_id):
    body = client.get(f"/posts/{post_id}/history").json()
    return body, sorted(body["entries"], key=lambda e: e["seq"])


def checked(client, text=None):
    body = {"text": text} if text else {"url": BUSES}
    return client.post("/checks", json=body).json()["post_id"]


def in_flight(client):
    """The chain jobs' transaction in flight (table 4.3: kept in their registration), or None."""
    return client.app.state.service.recorder.in_flight()


def mine(chain, at):
    """One block. The fake chain mines on demand; a real one (eth-tester) mines each transaction
    as it is sent, and `w3.testing.mine` adds an empty block."""
    if hasattr(chain, "mine"):
        chain.mine(at)
    else:
        chain.w3.testing.mine(1)


def confirm(chain, at):
    """Two confirmations (C.3) for what was sent: on the fake chain the block that holds it and
    one more; on eth-tester, which mined it already, one more."""
    if hasattr(chain, "mine"):
        chain.mine(at)
    mine(chain, at)


def test_entries_close_as_they_are_written_and_chain_their_hashes():
    facts, clock = FakeFactChecks("error"), Clock()
    client = make(facts=facts, clock=clock)
    post_id = checked(client)
    body, [first] = history(client, post_id)
    assert len(body["post_key"]) == 64 and int(body["post_key"], 16) >= 0
    assert (first["seq"], first["v"], first["prev_hash"]) == (1, 1, ZERO)
    assert first["entry_hash"] is not None and first["chain_status"] == "pending"
    assert first["day"] == DAY_1 and first["machine"] == first["after"]
    # Anyone can recompute the hash from the response and the counts (none yet).
    fields = audit_fields({**first, "real_votes": 0, "fake_votes": 0}, body["post_key"])
    assert entry_hash(fields) == first["entry_hash"]

    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    _, [first, votes] = history(client, post_id)
    assert votes["cause"] == "votes" and votes["entry_hash"] is None  # open until the day ends
    assert votes["prev_hash"] == first["entry_hash"]

    # A verdict supersedes the open entry: it closes, and the verdict's entry continues the chain.
    # The failed lookup is tried again the next day (table 4.9).
    facts.mode, facts.found = "ok", FOUND_FALSE
    clock.advance(days=1)
    assert client.post("/internal/recheck", headers=SCHED).json()["processed"] == 1
    body, [first, votes, verdict] = history(client, post_id)
    assert votes["entry_hash"] is not None and verdict["prev_hash"] == votes["entry_hash"]
    assert verdict["cause"] == "fact_check" and verdict["entry_hash"] is not None
    fields = audit_fields({**votes, "real_votes": 1, "fake_votes": 0}, body["post_key"])
    assert entry_hash(fields) == votes["entry_hash"]


def test_an_open_vote_entry_is_stored_open_shown_pending_and_never_sent():
    """Table 4.3, C.1: the day's vote entry is `open` in the store until it closes; the API shows
    it as pending, and no chain batch takes it."""
    client = make()
    post_id = checked(client)
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    service = client.app.state.service
    stored = service.store.get_entry(post_id, 2)
    assert (stored.cause, stored.chain_status, stored.entry_hash) == ("votes", "open", None)
    assert service.store.get_entry(post_id, 1).chain_status == "pending"
    _, [first, votes] = history(client, post_id)
    assert votes["chain_status"] == "pending" and votes["entry_hash"] is None
    assert run(client, "batch")["processed"] == 1
    assert in_flight(client).entries == [{"post_id": post_id, "seq": 1}]
    assert [(e.post_id, e.seq) for e in service.store.pending_entries(10)] == [(post_id, 1)]
    assert service.store.get_entry(post_id, 2).batch_id is None


@pytest.mark.threat("chain_personal_data")
def test_the_batch_job_sends_closed_entries_in_batches_and_marks_them_on_chain_once_mined():
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    posts = []
    for text in (None, "Claim one.", "Claim two."):
        posts.append(checked(client, text))
        clock.advance(seconds=1)  # so the oldest are known

    # One transaction a run (4.2.3): the two oldest entries; the third waits.
    summary = run(client, "batch")
    assert (summary["processed"], summary["failed"], len(summary["tx_hashes"])) == (2, 1, 1)
    slot = in_flight(client)
    assert [k["post_id"] for k in slot.entries] == posts[:2]
    assert slot.tx_hash == summary["tx_hashes"][0] and slot.status == "sent"
    for post_id in posts:
        _, [entry] = history(client, post_id)
        assert entry["tx_hash"] is None and entry["chain_status"] == "pending"
    # Nothing is sent while the transaction waits to be mined.
    again = run(client, "batch")
    assert (again["processed"], again["tx_hashes"], chain.broadcasts) == (0, [], 1)

    # One confirmation is not enough (C.3); with two, the first two are written back and the
    # same run sends the third.
    mined_at = START + timedelta(minutes=3)
    chain.mine(int(mined_at.timestamp()))
    clock.advance(minutes=15)
    assert run(client, "batch")["processed"] == 0
    assert history(client, posts[0])[1][0]["chain_status"] == "pending"
    chain.mine(int(mined_at.timestamp()))
    summary = run(client, "batch")
    assert (summary["processed"], summary["failed"], len(summary["tx_hashes"])) == (1, 0, 1)
    assert history(client, posts[0])[1][0]["chain_status"] == "on_chain"
    confirm(chain, int(mined_at.timestamp()))
    assert run(client, "batch")["processed"] == 0
    assert in_flight(client) is None
    for post_id in posts:
        body, [entry] = history(client, post_id)
        assert entry["chain_status"] == "on_chain"
        assert entry["recorded_at"] == "2026-11-07T10:03:00Z"
        assert entry["explorer_url"] == "https://sepolia.etherscan.io/tx/" + entry["tx_hash"]
        [event] = [e for e in chain.events if e["postKey"] == body["post_key"]]
        assert event["entryHash"] == entry["entry_hash"] and event["trustIndex"] == entry["after"]
    # NFR-PR-6: a record is the eight fields of table 4.7 and nothing about accounts.
    assert all(
        set(e) - {"event", "tx_hash"}
        == {
            "postKey",
            "trustIndex",
            "machineScore",
            "realVotes",
            "fakeVotes",
            "cause",
            "at",
            "entryHash",
        }
        for e in chain.events
    )


def test_a_failed_rpc_leaves_the_entries_pending_for_the_next_run():
    chain = FakeChain("error")
    client = make(chain)
    post_id = checked(client)
    summary = run(client, "batch")
    assert (summary["processed"], summary["failed"], summary["tx_hashes"]) == (0, 1, [])
    _, [entry] = history(client, post_id)
    assert entry["chain_status"] == "pending" and entry["tx_hash"] is None
    chain.mode = "ok"
    assert run(client, "batch")["processed"] == 1


def test_a_run_that_stopped_after_signing_broadcasts_the_same_transaction_next_time():
    chain = FakeChain("offline")
    client = make(chain)
    post_id = checked(client)
    summary = run(client, "batch")
    assert (summary["processed"], summary["failed"]) == (0, 1)
    _, [entry] = history(client, post_id)
    signed_hash = in_flight(client).tx_hash
    assert in_flight(client).status == "signed" and entry["tx_hash"] is None
    assert signed_hash is not None and chain.broadcasts == 0  # saved before it was broadcast

    chain.mode = "ok"
    summary = run(client, "batch")
    assert summary["processed"] == 0 and chain.broadcasts == 1
    confirm(chain, int(START.timestamp()) + 60)
    run(client, "batch")
    _, [entry] = history(client, post_id)
    assert entry["chain_status"] == "on_chain" and entry["tx_hash"] == signed_hash
    assert len(chain.events) == 1


def test_a_transaction_not_mined_in_time_is_replaced_with_the_same_nonce():
    chain, clock = FakeChain("drop"), Clock()
    client = make(chain, clock)
    post_id = checked(client)
    first_hash = run(client, "batch")["tx_hashes"][0]
    chain.mode = "ok"
    clock.advance(minutes=20)
    assert run(client, "batch")["tx_hashes"] == []  # not stuck yet
    clock.advance(minutes=15)
    summary = run(client, "batch")
    [second_hash] = summary["tx_hashes"]
    assert second_hash != first_hash
    slot = in_flight(client)
    assert (slot.nonce, slot.bump, slot.replaced) == (0, 1, [first_hash])
    _, [entry] = history(client, post_id)
    assert slot.tx_hash == second_hash and entry["chain_status"] == "pending"

    confirm(chain, int(clock.now.timestamp()))
    run(client, "batch")
    _, [entry] = history(client, post_id)
    assert entry["chain_status"] == "on_chain" and entry["tx_hash"] == second_hash
    assert [e["tx_hash"] for e in chain.events] == [second_hash]


def two_days(chain, clock, store=None):
    """Day 1: two posts, two votes on one of them. Day 2: a vote on the other. Everything sent,
    each transaction confirmed before the next run, and each day anchored once it has ended."""
    client = make(chain, clock, store)
    buses, pasted = checked(client), checked(client, "Buses are free from Monday.")
    for token in ("tok-alice", "tok-bob"):
        client.post(f"/posts/{buses}/vote", json={"vote": "real"}, headers=auth(token))
    run(client, "batch")  # the 15-minute job takes the first scores
    confirm(chain, int(clock.now.timestamp()) + 60)
    clock.advance(days=1)
    summary = run(client, "daily", day=DAY_1)  # day 1 has ended: closed, anchored, root sent
    confirm(chain, int(clock.now.timestamp()) + 60)
    client.post(f"/posts/{pasted}/vote", json={"vote": "fake"}, headers=auth("tok-alice"))
    clock.advance(days=1)
    run(client, "daily", day=DAY_2)
    confirm(chain, int(clock.now.timestamp()) + 60)
    run(client, "batch")  # the vote entries the daily runs closed
    confirm(chain, int(clock.now.timestamp()) + 60)
    run(client, "batch")  # written back
    run(client, "daily", day=DAY_2)
    return client, buses, pasted, summary


def test_the_daily_task_closes_the_days_votes_anchors_the_log_and_records_the_root():
    chain, clock = FakeChain(), Clock()
    client, buses, pasted, day_1 = two_days(chain, clock)
    audit_1 = client.get(f"/audit/{DAY_1}").json()
    audit_2 = client.get(f"/audit/{DAY_2}").json()
    body_b, entries_b = history(client, buses)
    body_p, entries_p = history(client, pasted)

    # Day 1: the first scores and the day's votes entry, closed, in (post_key, seq) order.
    closed_1 = sorted(
        [(body_b["post_key"], e) for e in entries_b[:2]] + [(body_p["post_key"], entries_p[0])],
        key=lambda pair: (pair[0], pair[1]["seq"]),
    )
    assert audit_1["leaves"] == [
        {"post_key": key, "seq": e["seq"], "entry_hash": e["entry_hash"], "erased": False}
        for key, e in closed_1
    ]
    assert (audit_1["leaves_before"], audit_1["entry_count"]) == (0, 3)
    leaves_1 = [leaf_hash(leaf["entry_hash"]) for leaf in audit_1["leaves"]]
    assert audit_1["merkle_root"] == merkle_root(leaves_1).hex() == day_1["merkle_root"]
    assert audit_1["chain_status"] == "on_chain" and audit_1["recorded_at"] is not None
    assert len(day_1["tx_hashes"]) == 1  # the day's root; its votes entry goes with a batch run

    # Day 2 extends the log by the second post's votes entry; day 1's entries did not change.
    assert (audit_2["leaves_before"], audit_2["entry_count"]) == (3, 4)
    assert audit_2["leaves"] == [
        {
            "post_key": body_p["post_key"],
            "seq": 2,
            "entry_hash": entries_p[1]["entry_hash"],
            "erased": False,
        }
    ]
    leaves_2 = leaves_1 + [leaf_hash(leaf["entry_hash"]) for leaf in audit_2["leaves"]]
    assert audit_2["merkle_root"] == merkle_root(leaves_2).hex()
    proof = consistency_proof(3, leaves_2)
    root_1, root_2 = bytes.fromhex(audit_1["merkle_root"]), bytes.fromhex(audit_2["merkle_root"])
    assert verify_consistency(3, 4, root_1, root_2, proof)
    assert entries_b[1]["chain_status"] == "on_chain" and entries_b[1]["cause"] == "votes"

    # The chain holds one DayRecorded per day and one ScoreRecorded per closed entry, no more.
    days = [e for e in chain.events if e["event"] == "DayRecorded"]
    assert [(d["day"], d["entryCount"], d["merkleRoot"]) for d in days] == [
        (20261107, 3, audit_1["merkle_root"]),
        (20261108, 4, audit_2["merkle_root"]),
    ]
    scores = [e for e in chain.events if e["event"] == "ScoreRecorded"]
    assert sorted(e["entryHash"] for e in scores) == sorted(
        e["entry_hash"] for e in entries_b + entries_p
    )
    assert client.get("/audit/2026-11-09").status_code == 404
    assert client.get("/audit/yesterday").status_code == 400


def by_day(day_events):
    """DayRecorded events by their day as YYYY-MM-DD."""
    return {f"{str(e['day'])[:4]}-{str(e['day'])[4:6]}-{str(e['day'])[6:]}": e for e in day_events}


def four_steps_pass_and_fail_on_tampering(client, store, buses, pasted, scores, day_events):
    """The outsider's four steps on the data two_days leaves, then on each kind of tampering:
    `scores` are the ScoreRecorded events, `day_events` the DayRecorded ones by day."""
    audits = [client.get(f"/audit/{day}").json() for day in (DAY_1, DAY_2)]
    for post_id in (buses, pasted):
        findings = check_history(client.get(f"/posts/{post_id}/history").json(), scores)
        assert passed(findings), findings
        assert {f.step for f in findings} == {2, 3}
    assert passed(check_days(audits, day_events))

    # A changed entry: the hash no longer recomputes (step 3) and the event differs (step 2).
    key = f"{buses}__1"
    original = store.history[key]["after"]
    store.history[key]["after"] = original + 1
    findings = check_history(client.get(f"/posts/{buses}/history").json(), scores)
    assert {f.step for f in findings if not f.ok} == {2, 3}
    store.history[key]["after"] = original

    # A deleted entry: the day's root no longer rebuilds (step 4).
    removed = store.history.pop(f"{pasted}__1")
    tampered = [client.get(f"/audit/{day}").json() for day in (DAY_1, DAY_2)]
    assert not passed(check_days(tampered, day_events))
    store.history[f"{pasted}__1"] = removed
    assert passed(check_days(audits, day_events))

    # A missing day: the days no longer follow one another (step 4).
    assert not passed(check_days(audits[1:], day_events))

    # A changed event: the entry and the chain disagree (step 2).
    event = scores[0]
    changed = [{**e, "trustIndex": int(e["trustIndex"]) + 1} if e is event else e for e in scores]
    assert not passed(
        check_history(client.get(f"/posts/{buses}/history").json(), changed)
        + check_history(client.get(f"/posts/{pasted}/history").json(), changed)
    )


@pytest.mark.threat("operator_or_stolen_account")
def test_the_outsiders_four_steps_pass_on_complete_data_and_fail_on_tampering():
    chain, clock, store = FakeChain(), Clock(), MemoryStore()
    client, buses, pasted, _ = two_days(chain, clock, store)
    scores = [e for e in chain.events if e["event"] == "ScoreRecorded"]
    day_events = by_day(e for e in chain.events if e["event"] == "DayRecorded")
    four_steps_pass_and_fail_on_tampering(client, store, buses, pasted, scores, day_events)


def test_the_script_reports_how_long_after_each_entry_it_was_recorded():
    """4.1.8: step 2 reports the seconds between the entry's time and its block's, and
    how long a pending entry has waited; beyond two hours either is late, which fails no step."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    post_id = checked(client)
    run(client, "batch")
    confirm(chain, int(START.timestamp()) + 3 * 3600)  # three hours after the entry
    run(client, "batch")
    later = checked(client, "Buses are free from Monday.")
    events = [e for e in chain.events if e["event"] == "ScoreRecorded"]

    findings = check_history(client.get(f"/posts/{post_id}/history").json(), events)
    [lag] = [f for f in findings if "recorded" in f.detail]
    assert lag == Finding(2, True, "seq 1: recorded 10800 s after the entry, late", True)
    assert passed(findings) and late(findings) == [lag]

    now = START + timedelta(minutes=30)
    findings = check_history(client.get(f"/posts/{later}/history").json(), events, now)
    assert [f.detail for f in findings if "pending for" in f.detail] == [
        "seq 1: pending for 1800 s"
    ]
    assert passed(findings) and late(findings) == []
    findings = check_history(
        client.get(f"/posts/{later}/history").json(), events, now + timedelta(hours=2)
    )
    assert passed(findings) and [f.detail for f in late(findings)] == [
        "seq 1: pending for 9000 s, late"
    ]


def test_an_entry_mined_under_two_confirmations_is_matched_and_still_reported_as_waiting():
    """C.3: an entry is on_chain after two confirmations. Before that its event can be on the
    chain already: the script compares it (steps 2 and 3) and still reports how long the entry
    has waited, late beyond two hours."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    post_id = checked(client)
    run(client, "batch")
    mine(chain, int(START.timestamp()) + 60)  # one block: one confirmation
    run(client, "batch")
    body = client.get(f"/posts/{post_id}/history").json()
    assert body["entries"][0]["chain_status"] == "pending"
    events = [e for e in chain.events if e["event"] == "ScoreRecorded"]
    assert len(events) == 1
    findings = check_history(body, events, START + timedelta(hours=3))
    assert passed(findings) and {f.step for f in findings} == {2, 3}
    assert [f.detail for f in late(findings)] == ["seq 1: pending for 10800 s, late"]


def test_the_walk_back_stops_at_a_day_without_an_anchor():
    """Every day has its anchor: a gap ends the walk, and the day after it, which does not start
    the log, fails step 4."""
    bodies = {
        "2026-11-07": {"day": "2026-11-07", "leaves_before": 0},
        "2026-11-09": {"day": "2026-11-09", "leaves_before": 3},
        "2026-11-10": {"day": "2026-11-10", "leaves_before": 4},
    }
    days = collect_days(bodies.get, "2026-11-10")
    assert [d["day"] for d in days] == ["2026-11-09", "2026-11-10"]
    assert collect_days(bodies.get, "2026-11-08") == []
    assert [d["day"] for d in collect_days(bodies.get, "2026-11-07")] == ["2026-11-07"]
