"""The chain jobs' runs (4.1.8, 4.2.2, 4.2.3, C.3, C.7) with the fake chain: one transaction in
flight, kept in the jobs' registration and saved before it is broadcast; on_chain after two
confirmations; the receipt's wait; a run stopped anywhere and run again sends every entry and every
day's root exactly once (4.3); a lease taken over stops the run; and one anchor and one
DayRecorded per day, back-filled in date order."""

from datetime import UTC, datetime

import pytest

from backend.adapters.chain import ChainError, FakeChain, Receipt
from backend.adapters.store import DayAnchor, HistoryEntry
from backend.pipeline.audit import leaf_hash, merkle_root
from backend.pipeline.chain_recorder import ready_at
from backend.pipeline.verify import check_days, passed
from backend.times import iso

from .conftest import auth
from .invariants import SETTLED_BY_HAND, check_invariants
from .test_chain import (
    DAY_1,
    DAY_2,
    SCHED,
    START,
    Clock,
    checked,
    confirm,
    history,
    in_flight,
    make,
    run,
)
from .test_check_life import CountingStore
from .test_store import job_document

AT = int(START.timestamp()) + 60


class Stop(Exception):
    """The instance stops here (recycled, or out of time): nothing after this point happens."""


class StoppingChain(FakeChain):
    """A fake chain that can stop the run once, just before a broadcast or just after one."""

    def __init__(self):
        super().__init__()
        self.stop = None

    def broadcast(self, raw):
        if self.stop == "before broadcast":
            self.stop = None
            raise Stop
        super().broadcast(raw)
        if self.stop == "after broadcast":
            self.stop = None
            raise Stop


class RevertingChain(FakeChain):
    """A fake chain whose next block reverts what it holds: a receipt with status 0 and no
    events."""

    def __init__(self):
        super().__init__()
        self.revert_next = False

    def mine(self, at):
        if not self.revert_next:
            return super().mine(at)
        self.revert_next = False
        self.blocks += 1
        for nonce, (tx_hash, _) in self.mempool.items():
            self.mined[tx_hash] = Receipt(False, self.blocks, at)
            self.mined_nonces.add(nonce)
        self.mempool.clear()


def stop_once(monkeypatch, recorder, name):
    """The recorder's step `name` stops the run the next time it is reached."""
    original = getattr(recorder, name)

    def stopped(*args, **kwargs):
        monkeypatch.setattr(recorder, name, original)
        raise Stop

    monkeypatch.setattr(recorder, name, stopped)


def run_stopped(client, job, **query):
    """A run that stops partway: its response, if any, is an error."""
    params = "&".join(f"{k}={v}" for k, v in query.items())
    try:
        response = client.post(
            f"/internal/chain/{job}" + (f"?{params}" if params else ""), headers=SCHED
        )
    except Stop:
        return
    assert response.status_code == 503, response.text


def events(chain, name):
    return [e for e in chain.events if e["event"] == name]


def all_entries(client, post_ids):
    return [e for post_id in post_ids for e in history(client, post_id)[1]]


# ------------------------------------------------------------------ two confirmations, the wait


def test_a_reverted_transaction_frees_its_entries_for_the_next_batch():
    chain, clock = RevertingChain(), Clock()
    client = make(chain, clock)
    post_id = checked(client)
    [first_hash] = run(client, "batch")["tx_hashes"]
    chain.revert_next = True
    confirm(chain, AT)
    # The reverted transaction wrote nothing; the entry is pending and the same run sends it again.
    summary = run(client, "batch")
    assert (summary["processed"], summary["failed"]) == (1, 0)
    [second_hash] = summary["tx_hashes"]
    _, [entry] = history(client, post_id)
    assert entry["chain_status"] == "pending" and entry["tx_hash"] is None
    assert in_flight(client).tx_hash == second_hash != first_hash
    confirm(chain, AT)
    run(client, "batch")
    _, [entry] = history(client, post_id)
    assert (entry["chain_status"], entry["tx_hash"]) == ("on_chain", second_hash)
    assert [e["tx_hash"] for e in events(chain, "ScoreRecorded")] == [second_hash]
    assert client.app.state.service.metrics.snapshot()["chain_reverted:entries"] == 1


def test_a_reverted_root_frees_its_day_for_the_next_root():
    chain, clock = RevertingChain(), Clock()
    client = make(chain, clock)
    checked(client)
    run(client, "batch")
    confirm(chain, AT)
    run(client, "batch")
    clock.advance(days=1)
    [first_hash] = run(client, "daily")["tx_hashes"]
    assert client.get(f"/audit/{DAY_1}").json()["tx_hash"] == first_hash
    chain.revert_next = True
    confirm(chain, AT)
    summary = run(client, "daily")
    assert summary["processed"] == 1 and summary["tx_hashes"][0] != first_hash
    confirm(chain, AT)
    run(client, "batch")  # either job writes back what the other sent
    audit = client.get(f"/audit/{DAY_1}").json()
    assert audit["chain_status"] == "on_chain" and audit["tx_hash"] == summary["tx_hashes"][0]
    assert [e["day"] for e in events(chain, "DayRecorded")] == [20261107]


def test_a_run_that_waits_for_its_receipt_writes_back_in_the_same_run():
    """4.2.3: a batch run waits up to three minutes for the receipt; here each pause mines a
    block, so the two confirmations come within the run."""
    chain, clock, pauses = FakeChain(), Clock(), []

    def sleep(seconds):
        pauses.append(seconds)
        chain.mine(AT)

    client = make(chain, clock, sleep=sleep, chain_receipt_wait_s=180)
    post_id = checked(client)
    summary = run(client, "batch")
    assert (summary["processed"], len(summary["tx_hashes"])) == (1, 1)
    _, [entry] = history(client, post_id)
    assert entry["chain_status"] == "on_chain" and in_flight(client) is None
    assert pauses == [5.0, 5.0]  # no receipt, then one confirmation, then two


def test_a_receipt_that_does_not_come_ends_the_run_after_the_wait():
    """4.2.3: three minutes, asked every five seconds; then the run returns and the next one
    asks first."""
    chain, pauses = FakeChain("drop"), []
    client = make(chain, sleep=pauses.append, chain_receipt_wait_s=180)
    checked(client)
    assert run(client, "batch")["processed"] == 1
    assert pauses == [5.0] * 36 and in_flight(client).status == "sent"


# ------------------------------------------------------------------ a run stopped anywhere

ROWS = [
    "before the save",
    "after the save",
    "after the broadcast, mined meanwhile",
    "after the broadcast, not mined",
    "under two confirmations",
    "before the write-back",
]


def stopped_run(row, monkeypatch, client, chain, job, **query):
    """One run of `job` that stops at `row` of the table of where a run can stop."""
    recorder, before = client.app.state.service.recorder, chain.broadcasts
    if row == "before the save":
        stop_once(monkeypatch, recorder, "_save_new")
        run_stopped(client, job, **query)
        assert in_flight(client) is None and chain.broadcasts == before
    elif row == "after the save":
        chain.stop = "before broadcast"
        run_stopped(client, job, **query)
        assert in_flight(client).status == "signed" and chain.broadcasts == before
    elif row.startswith("after the broadcast"):
        chain.stop = "after broadcast"
        run_stopped(client, job, **query)
        assert in_flight(client).status == "signed" and chain.broadcasts == before + 1
        if row.endswith("mined meanwhile"):
            confirm(chain, AT)
    elif row == "under two confirmations":
        run(client, job, **query)
        chain.mine(AT)
        assert run(client, job, **query)["tx_hashes"] == [] and in_flight(client) is not None
    else:
        run(client, job, **query)
        confirm(chain, AT)
        stop_once(monkeypatch, recorder, "_write_back")
        run_stopped(client, job, **query)
        assert in_flight(client).status == "sent"


def settled_runs(client, chain, job, **query):
    """The reruns: each run after the one before has been confirmed."""
    for _ in range(3):
        run(client, job, **query)
        confirm(chain, AT)
    run(client, job, **query)


@pytest.mark.parametrize("row", ROWS)
def test_a_batch_run_stopped_anywhere_records_each_entry_once(row, monkeypatch):
    chain, clock = StoppingChain(), Clock()
    client = make(chain, clock)
    posts = [checked(client), checked(client, "Buses are free from Monday.")]
    stopped_run(row, monkeypatch, client, chain, "batch")
    settled_runs(client, chain, "batch")
    entries = all_entries(client, posts)
    assert all(e["chain_status"] == "on_chain" for e in entries)
    scores = [e["entryHash"] for e in events(chain, "ScoreRecorded")]
    assert sorted(scores) == sorted(e["entry_hash"] for e in entries)
    assert in_flight(client) is None
    assert check_invariants(client.app.state.service.store, SETTLED_BY_HAND) == []


@pytest.mark.parametrize("row", ROWS)
def test_a_daily_run_stopped_anywhere_records_the_days_root_once(row, monkeypatch):
    chain, clock = StoppingChain(), Clock()
    client = make(chain, clock)
    post_id = checked(client)
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    run(client, "batch")
    confirm(chain, AT)
    run(client, "batch")
    clock.advance(days=1)
    stopped_run(row, monkeypatch, client, chain, "daily", day=DAY_1)
    settled_runs(client, chain, "daily", day=DAY_1)
    settled_runs(client, chain, "batch")  # the vote entry the daily run closed
    audit = client.get(f"/audit/{DAY_1}").json()
    days = events(chain, "DayRecorded")
    assert [(d["day"], d["merkleRoot"]) for d in days] == [(20261107, audit["merkle_root"])]
    assert audit["chain_status"] == "on_chain" and audit["tx_hash"] == days[0]["tx_hash"]
    entries = all_entries(client, [post_id])
    assert all(e["chain_status"] == "on_chain" for e in entries)
    scores = [e["entryHash"] for e in events(chain, "ScoreRecorded")]
    assert sorted(scores) == sorted(e["entry_hash"] for e in entries)
    assert in_flight(client) is None
    assert check_invariants(client.app.state.service.store, SETTLED_BY_HAND) == []


def test_a_used_nonce_whose_transaction_was_mined_is_waited_for_not_sent_again():
    """4.2.2, 4.3: the run that broadcast stopped before saving `sent`; the transaction
    was mined. The rerun's broadcast finds the nonce used, asks for the receipts first, finds it,
    and writes it back: no second transaction, no second event."""
    chain, clock = StoppingChain(), Clock()
    client = make(chain, clock, sleep=lambda seconds: None, chain_receipt_wait_s=5)
    post_id = checked(client)
    chain.stop = "after broadcast"
    run_stopped(client, "batch")
    signed_hash = in_flight(client).tx_hash
    confirm(chain, AT)
    summary = run(client, "batch")
    assert summary["processed"] == 0 and summary["tx_hashes"] == []
    _, [entry] = history(client, post_id)
    assert (entry["chain_status"], entry["tx_hash"]) == ("on_chain", signed_hash)
    assert [e["tx_hash"] for e in events(chain, "ScoreRecorded")] == [signed_hash]
    assert in_flight(client) is None


class LateReceipt(StoppingChain):
    """A fake chain that does not show a receipt the first `misses` times it is asked: the
    transaction was mined between the ask and the broadcast."""

    def __init__(self):
        super().__init__()
        self.misses = 0

    def receipt(self, tx_hash):
        if self.misses:
            self.misses -= 1
            return None
        return super().receipt(tx_hash)


def test_a_used_nonce_met_at_the_broadcast_asks_for_the_receipts_before_signing_again():
    """4.2.2, 4.3: the run asked for the receipt, found none, and broadcast the saved bytes
    again; meanwhile the transaction was mined, so the node says the nonce is used. The receipts
    are asked for once more before anything is signed with a fresh nonce: the transaction is
    found and written back, and no second one ever reaches the chain."""
    chain, clock = LateReceipt(), Clock()
    client = make(chain, clock, sleep=lambda seconds: None, chain_receipt_wait_s=5)
    post_id = checked(client)
    chain.stop = "after broadcast"
    run_stopped(client, "batch")
    signed_hash = in_flight(client).tx_hash
    confirm(chain, AT)
    chain.misses = 1
    summary = run(client, "batch")
    assert summary["tx_hashes"] == []
    _, [entry] = history(client, post_id)
    assert (entry["chain_status"], entry["tx_hash"]) == ("on_chain", signed_hash)
    assert in_flight(client) is None
    chain.mine(AT)  # whatever else was broadcast would be mined now
    assert [e["tx_hash"] for e in events(chain, "ScoreRecorded")] == [signed_hash]


def test_a_replaced_transaction_whose_first_hash_is_mined_is_written_back_with_that_hash():
    """C.3: the hashes a transaction replaced are kept and their receipts asked for. When the
    first one is mined after all, the entries are written back with it, the mined one, and
    nothing is sent again."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    post_id = checked(client)
    [first_hash] = run(client, "batch")["tx_hashes"]
    clock.advance(minutes=31)
    # The replacement is signed and saved, but the node does not take its broadcast.
    chain.mode = "offline"
    assert run(client, "batch")["tx_hashes"] == []
    flight = in_flight(client)
    assert (flight.status, flight.replaced, flight.bump) == ("signed", [first_hash], 1)
    chain.mode = "ok"
    confirm(chain, AT)  # the first transaction is mined after all
    run(client, "batch")
    _, [entry] = history(client, post_id)
    assert (entry["chain_status"], entry["tx_hash"]) == ("on_chain", first_hash)
    assert in_flight(client) is None
    chain.mine(AT)
    assert [e["tx_hash"] for e in events(chain, "ScoreRecorded")] == [first_hash]


def test_nothing_is_signed_over_a_transaction_in_flight_or_for_a_root_that_has_one():
    """4.1.8, the decision on missed days: one transaction in flight, and one per day's root.
    While the slot is full, or for a day whose anchor already names a transaction, a new one is
    neither saved nor broadcast."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    service = client.app.state.service
    store, recorder = service.store, service.recorder
    checked(client)
    run(client, "batch")  # the entries' transaction is in flight
    flight, broadcasts = in_flight(client), chain.broadcasts
    run_id, _ = service.leases.claim("chain", 900)
    pending = store.pending_entries(10)
    assert pending and recorder.send_entries(run_id, pending, []) is False
    assert in_flight(client) == flight and chain.broadcasts == broadcasts
    service.leases.release("chain", run_id)

    confirm(chain, AT)
    run(client, "batch")
    clock.advance(days=1)
    run(client, "daily")  # day 1's root is sent, and its anchor names the transaction
    confirm(chain, AT)
    run(client, "batch")  # written back: the slot is empty again
    anchor = store.get_anchor(DAY_1)
    assert anchor.tx_hash is not None and in_flight(client) is None
    run_id, _ = service.leases.claim("chain", 900)
    broadcasts = chain.broadcasts
    assert recorder.send_day(run_id, anchor, []) is False
    assert in_flight(client) is None and chain.broadcasts == broadcasts
    assert len(events(chain, "DayRecorded")) == 1


class FailsOnce(FakeChain):
    """A fake chain whose next ask for the nonce fails."""

    def __init__(self):
        super().__init__()
        self.fail_next = False

    def nonce(self):
        if self.fail_next:
            self.fail_next = False
            raise ChainError("the node did not answer")
        return super().nonce()


def test_the_batch_job_sends_a_waiting_root_before_any_entries():
    """4.2.3: one transaction a run, the oldest day root not recorded yet when there is one,
    otherwise the entries. A root the daily run could not send goes with the next batch run, and
    while a root waits no entries go, also in a run that fails to send the root."""
    chain, clock = FailsOnce(), Clock()
    client = make(chain, clock)
    checked(client)
    clock.advance(days=1)
    chain.mode = "error"
    summary = run(client, "daily")  # the anchor is saved; the chain does not answer
    assert (summary["processed"], summary["failed"], summary["tx_hashes"]) == (0, 1, [])
    chain.mode = "ok"

    chain.fail_next = True
    summary = run(client, "batch")  # the root cannot be signed: the entry does not go instead
    assert (summary["processed"], summary["tx_hashes"]) == (0, [])
    assert in_flight(client) is None and chain.broadcasts == 0

    summary = run(client, "batch")
    assert summary["processed"] == 1 and in_flight(client).kind == "day"
    confirm(chain, AT)
    summary = run(client, "batch")  # the root is written back, then the entry goes
    assert summary["processed"] == 1 and in_flight(client).kind == "entries"
    assert [e["event"] for e in chain.events] == ["DayRecorded"]


class TakeOver(FakeChain):
    """While the run asks the wallet's balance, its lease is taken over by another run."""

    def __init__(self):
        super().__init__()
        self.store = None

    def balance_wei(self):
        registration = self.store.get_job("chain")
        registration.run_id = "run_other"
        self.store.put_job(registration)
        return super().balance_wei()


def test_a_run_whose_lease_was_taken_over_stops_before_anything_is_saved_or_sent():
    """C.7: each step checks that the registration is still the run's own; a run taken
    over stops, answers what it did, and leaves the registration to the run that took over."""
    chain = TakeOver()
    client = make(chain)
    chain.store = client.app.state.service.store
    post_id = checked(client)
    summary = run(client, "batch")
    # Nothing sent; the one entry is still waiting.
    assert (summary["processed"], summary["failed"], summary["tx_hashes"]) == (0, 1, [])
    registration = chain.store.get_job("chain")
    assert registration.run_id == "run_other" and registration.in_flight is None
    assert chain.broadcasts == 0
    assert history(client, post_id)[1][0]["chain_status"] == "pending"
    assert client.app.state.service.metrics.snapshot()["lease_lost:chain_batch"] == 1


@pytest.mark.parametrize("voted", [True, False], ids=["a vote entry to close", "no vote"])
def test_a_daily_run_whose_lease_was_taken_over_anchors_nothing_and_closes_no_entry(voted):
    """C.7: saving a day's anchor and closing its vote entries are writes of the run too, each
    behind the lease; a run that was taken over makes none of them."""
    chain, clock = TakeOver(), Clock()
    client = make(chain, clock)
    store = chain.store = client.app.state.service.store
    post_id = checked(client)
    if voted:
        client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    clock.advance(days=1)
    summary = run(client, "daily")
    assert (summary["processed"], summary["tx_hashes"], summary["merkle_root"]) == (0, [], None)
    assert store.get_anchor(DAY_1) is None
    if voted:
        assert store.get_entry(post_id, 2).entry_hash is None  # the vote entry is still open
    assert chain.broadcasts == 0
    assert client.app.state.service.metrics.snapshot()["lease_lost:chain_daily"] == 1


# ------------------------------------------------------------------ one anchor per day


def test_missed_days_are_anchored_one_by_one_and_recorded_in_date_order():
    """Decision on missed days: one run anchors each day the job missed, each from the one before,
    and records each day's root, waiting for each before the next, so DayRecorded follows the
    dates. A day with no entry has the day before's root and count."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock, sleep=lambda seconds: chain.mine(AT), chain_receipt_wait_s=180)
    checked(client)  # 2026-11-07
    clock.advance(days=2)
    checked(client, "Buses are free from Monday.")  # 2026-11-09; nothing on 2026-11-08
    clock.advance(days=1)
    summary = run(client, "daily")
    assert (summary["processed"], summary["failed"], len(summary["tx_hashes"])) == (3, 0, 3)
    days = ("2026-11-07", "2026-11-08", "2026-11-09")
    audits = [client.get(f"/audit/{day}").json() for day in days]
    leaves, before = [], 0
    for audit in audits:
        assert audit["leaves_before"] == before and audit["chain_status"] == "on_chain"
        leaves += [leaf_hash(leaf["entry_hash"]) for leaf in audit["leaves"]]
        assert (audit["entry_count"], audit["merkle_root"]) == (
            len(leaves),
            merkle_root(leaves).hex(),
        )
        before = audit["entry_count"]
    assert audits[1]["leaves"] == [] and audits[1]["merkle_root"] == audits[0]["merkle_root"]
    recorded = events(chain, "DayRecorded")
    assert [(d["day"], d["entryCount"], d["merkleRoot"]) for d in recorded] == [
        (20261107, 1, audits[0]["merkle_root"]),
        (20261108, 1, audits[0]["merkle_root"]),
        (20261109, 2, audits[2]["merkle_root"]),
    ]
    assert summary["merkle_root"] == audits[2]["merkle_root"]
    # The outsider's step 4 takes every day. Without the empty day the count still continues, so
    # only the dates show that a day is missing.
    day_events = {day: event for day, event in zip(days, recorded, strict=True)}
    assert passed(check_days(audits, day_events))
    gap = check_days([audits[0], audits[2]], day_events)
    assert [f.detail for f in gap if not f.ok] == ["2026-11-09: the day before it has no anchor"]


def test_a_day_that_has_its_anchor_keeps_it_when_a_run_computes_the_day_again(monkeypatch):
    """The decision on missed days: one anchor per day. A run that works from a stale view (it
    read the newest anchor before another run saved this day's) computes the day again; the saved
    anchor, with the hash and the block time of its root, is not written again, so the root is
    not sent a second time."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock, sleep=lambda seconds: chain.mine(AT), chain_receipt_wait_s=180)
    service = client.app.state.service
    store = service.store
    checked(client)
    clock.advance(days=1)
    assert run(client, "daily")["processed"] == 1
    saved = store.get_anchor(DAY_1)
    assert saved.tx_hash is not None and saved.recorded_at is not None
    monkeypatch.setattr(store, "latest_anchor_before", lambda day: None)
    run_id, _ = service.leases.claim("chain", 900)
    assert service.recorder.anchor_days(run_id, DAY_1) == [saved]
    assert store.get_anchor(DAY_1) == saved and store.unrecorded_anchors() == []


def test_a_daily_run_counts_the_roots_it_could_not_send_while_the_slot_is_busy():
    """`failed` is the anchored days whose root is still to be sent, also when the transaction in
    flight is not confirmed and no root can go this run."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    checked(client)
    assert run(client, "batch")["processed"] == 1  # in flight from here on: never mined
    clock.advance(days=2)
    summary = run(client, "daily")
    assert (summary["processed"], summary["failed"]) == (0, 2)
    store = client.app.state.service.store
    assert [a.day for a in store.unrecorded_anchors()] == [DAY_1, DAY_2]
    # What the run broadcast is the replacement of the entries' transaction, stuck for two days.
    assert in_flight(client).kind == "entries" and summary["tx_hashes"] == [
        in_flight(client).tx_hash
    ]


def test_a_day_that_has_not_ended_is_not_anchored_and_an_anchored_day_is_not_computed_again(
    monkeypatch,
):
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    checked(client)
    for day in (DAY_1, DAY_2):  # today, and tomorrow: not yet
        summary = run(client, "daily", day=day)
        assert (summary["processed"], summary["tx_hashes"]) == (0, [])
        assert summary["merkle_root"] is None  # the day it was given has no anchor
    assert client.get(f"/audit/{DAY_1}").status_code == 404
    clock.advance(days=1)
    assert run(client, "daily")["processed"] == 1
    confirm(chain, AT)
    anchor = client.app.state.service.store.get_anchor(DAY_1)
    store, read = client.app.state.service.store, []
    original = store.history_closed_on
    monkeypatch.setattr(store, "history_closed_on", lambda day: read.append(day) or original(day))
    broadcasts = chain.broadcasts
    summary = run(client, "daily", day=DAY_1)
    assert (summary["processed"], summary["tx_hashes"], chain.broadcasts) == (0, [], broadcasts)
    assert read == []
    stored = store.get_anchor(DAY_1)
    assert (stored.merkle_root, stored.entry_count) == (anchor.merkle_root, anchor.entry_count)
    assert stored.recorded_at is not None  # the rerun wrote back the root's receipt
    assert summary["merkle_root"] == anchor.merkle_root
    # Given today, the run anchors nothing new and names no root: today has no anchor.
    assert run(client, "daily", day=DAY_2)["merkle_root"] is None


def test_a_vote_entry_closed_by_the_daily_run_goes_with_the_next_batch_run():
    """4.2.3: the daily job sends one transaction, the day's root; the vote entries it closed are
    pending like any other and the batch job sends them."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    post_id = checked(client)
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    run(client, "batch")
    confirm(chain, AT)
    run(client, "batch")
    clock.advance(days=1)
    run(client, "daily")
    _, [first, votes] = history(client, post_id)
    assert votes["entry_hash"] is not None and votes["chain_status"] == "pending"
    assert in_flight(client).kind == "day" and len(events(chain, "ScoreRecorded")) == 1
    confirm(chain, AT)
    assert run(client, "batch")["processed"] == 1
    assert in_flight(client).entries == [{"post_id": post_id, "seq": 2}]
    confirm(chain, AT)
    run(client, "batch")
    _, [first, votes] = history(client, post_id)
    assert votes["chain_status"] == "on_chain"


def test_both_chain_summaries_carry_the_backlog_at_the_end_of_the_run():
    """Table 4.10: the entries waiting for the chain and how long the oldest of them has waited
    since it was closed, measured when the run ends."""
    clock = Clock()
    client = make(FakeChain("drop"), clock)
    checked(client)
    clock.advance(minutes=5)
    for text in ("Claim one.", "Claim two."):
        checked(client, text)
    clock.advance(minutes=5)
    summary = run(client, "batch")
    # Two were sent and are not mined: all three still wait, the first one for ten minutes and
    # the others for five. The age is the oldest one's.
    assert (summary["processed"], summary["pending"], summary["oldest_pending_seconds"]) == (
        2,
        3,
        600,
    )
    clock.advance(minutes=5)
    summary = run(client, "daily")
    assert (summary["pending"], summary["oldest_pending_seconds"]) == (3, 900)
    assert "due_left" not in summary


def test_a_votes_entry_has_waited_since_it_was_closed_not_since_its_last_vote():
    """Table 4.10: a votes entry can be sent only once it is closed, here by the daily run at
    00:10, so its wait counts from then, not from its last vote at 18:00 the day before."""
    chain, clock = FakeChain(), Clock()
    client = make(chain, clock)
    post_id = checked(client)
    client.post(f"/posts/{post_id}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    run(client, "batch")
    confirm(chain, AT)
    assert run(client, "batch")["pending"] == 0
    clock.advance(hours=6, minutes=10)  # 00:10 in Kuala Lumpur, the next day
    summary = run(client, "daily")
    assert (summary["pending"], summary["oldest_pending_seconds"]) == (1, 0)
    votes = client.app.state.service.store.get_entry(post_id, 2)
    assert (votes.cause, votes.closed_at) == ("votes", iso(clock.now))
    assert votes.at < votes.closed_at
    clock.advance(minutes=30)
    # Sent by this run and not mined yet: it has waited the half hour since it was closed.
    summary = run(client, "batch")
    assert (summary["pending"], summary["oldest_pending_seconds"]) == (1, 1800)


def test_the_wait_of_an_entry_counts_from_its_closing_and_from_its_time_without_one():
    entry = HistoryEntry("x:1", 2, "2026-10-12T06:00:00Z", "2026-10-12", 50, 51, "votes")
    assert ready_at(entry) == datetime(2026, 10, 12, 6, 0, tzinfo=UTC)
    entry.closed_at = "2026-10-12T09:00:00Z"
    assert ready_at(entry) == datetime(2026, 10, 12, 9, 0, tzinfo=UTC)


class Wallet(FakeChain):
    """A fake chain whose balance the test sets; None makes the read fail."""

    def __init__(self, balance):
        super().__init__()
        self.balance = balance

    def balance_wei(self):
        if self.balance is None:
            raise ChainError("the RPC provider did not answer")
        return self.balance


def logged(monkeypatch, client, name):
    """The fields of every `name` event the service logs from now on."""
    metrics, found = client.app.state.service.metrics, []
    original = metrics.event

    def event(event_name, **fields):
        if event_name == name:
            found.append(fields)
        original(event_name, **fields)

    monkeypatch.setattr(metrics, "event", event)
    return found


ETH = 10**18


def anchored(store, day, balance_wei):
    """A day's anchor already recorded, with the balance its daily run read."""
    store.put_anchor(
        DayAnchor(
            day=day,
            leaves_before=0,
            entry_count=0,
            merkle_root="00" * 32,
            subtree_hashes=[],
            tx_hash="0x" + "ab" * 32,
            recorded_at="2026-11-01T00:00:00Z",
            balance_wei=None if balance_wei is None else str(balance_wei),
        )
    )


@pytest.mark.parametrize("job", ["batch", "daily"])
def test_every_chain_run_carries_the_balance_it_read_at_its_start(monkeypatch, job):
    client = make(Wallet(ETH))
    low = logged(monkeypatch, client, "chain_balance_low")
    summary = run(client, job)
    assert (summary["balance_wei"], summary["balance_days_left"]) == (str(ETH), None)
    assert low == []


@pytest.mark.parametrize("job", ["batch", "daily"])
def test_a_balance_that_cannot_be_read_is_null_and_a_failure_of_the_chain(monkeypatch, job):
    client = make(Wallet(None))
    failures = logged(monkeypatch, client, "external_failure")
    summary = run(client, job)
    assert (summary["balance_wei"], summary["balance_days_left"]) == (None, None)
    assert failures == [{"dependency": "chain", "kind": "error"}]


def test_a_balance_below_the_threshold_warns_once(monkeypatch):
    client = make(Wallet(ETH // 100))  # 0.01 ETH, under 0.05
    low = logged(monkeypatch, client, "chain_balance_low")
    run(client, "batch")
    assert low == [{"reason": "threshold", "balance_wei": str(ETH // 100)}]


def test_the_days_left_come_from_the_anchor_a_week_before_the_newest(monkeypatch):
    """Table 4.10: 0.2 ETH a week ago and 0.1 ETH now is 0.1 ETH a week, so 7 days are left, fewer
    than 14: a warning, though the balance is over 0.05 ETH."""
    chain = Wallet(ETH // 10)
    client = make(chain)
    store = client.app.state.service.store
    anchored(store, "2026-10-30", ETH // 5)
    anchored(store, "2026-11-06", ETH // 8)
    low = logged(monkeypatch, client, "chain_balance_low")
    summary = run(client, "batch")
    assert summary["balance_days_left"] == 7.0
    assert low == [{"reason": "runway", "balance_wei": str(ETH // 10), "balance_days_left": 7.0}]
    # Spending a twentieth of that leaves 140 days: no warning.
    anchored(store, "2026-10-30", ETH // 10 + ETH // 200)
    summary = run(client, "batch")
    assert summary["balance_days_left"] == 140.0 and len(low) == 1


def test_the_days_left_are_rounded_half_up_to_one_place():
    """B.9: 0.41 ETH left after 0.28 ETH in a week lasts 10.25 days, which is 10.3."""
    client = make(Wallet(41 * ETH // 100))
    store = client.app.state.service.store
    anchored(store, "2026-10-30", 69 * ETH // 100)
    anchored(store, "2026-11-06", ETH // 2)
    assert run(client, "batch")["balance_days_left"] == 10.3


@pytest.mark.parametrize(
    "week_before", [ETH // 20, ETH // 10, None], ids=["top-up", "same", "none"]
)
def test_no_days_left_after_a_top_up_or_without_last_weeks_balance(monkeypatch, week_before):
    client = make(Wallet(ETH // 10))
    store = client.app.state.service.store
    anchored(store, "2026-10-30", week_before)
    anchored(store, "2026-11-06", ETH // 8)
    low = logged(monkeypatch, client, "chain_balance_low")
    assert run(client, "batch")["balance_days_left"] is None
    assert low == []


def test_the_daily_run_keeps_the_balance_it_read_on_the_days_anchor():
    chain, clock = Wallet(ETH // 3), Clock()
    client = make(chain, clock)
    checked(client)
    clock.advance(days=1)
    run(client, "daily")
    assert client.app.state.service.store.get_anchor(DAY_1).balance_wei == str(ETH // 3)
    chain.balance = None
    clock.advance(days=1)
    run(client, "daily")
    assert client.app.state.service.store.get_anchor(DAY_2).balance_wei is None


def test_the_registration_keeps_the_slot_and_has_no_expiry():
    """Table 4.3: one registration for both chain jobs, holding the transaction in flight
    between runs; no expires_at, so the TTL of `checks` never removes it."""
    client = make(FakeChain("drop"))
    checked(client)
    run(client, "batch")
    registration = client.app.state.service.store.get_job("chain")
    assert registration.run_id is None and registration.lease_until is None
    flight = registration.flight()
    assert (flight.kind, flight.status, flight.nonce, flight.bump) == ("entries", "sent", 0, 0)
    _, [entry] = history(client, flight.entries[0]["post_id"])
    assert flight.records[0]["entry_hash"] == entry["entry_hash"]
    assert "expires_at" not in job_document(client.app.state.service.store, "chain")


# ------------------------------------------------------------------ reads and writes (table 4.8)


class CountingChainStore(CountingStore):
    """Counts documents as Firestore bills them: each one a query returns, or one for a query
    that returns none; a count query is one."""

    def _query(self, found):
        self.reads.extend(["query"] * max(1, len(found)))
        return found

    def pending_entries(self, limit):
        return self._query(super().pending_entries(limit))

    def count_pending(self):
        self.reads.append("count")
        return super().count_pending()

    def history_on_day(self, day, cause):
        return self._query(super().history_on_day(day, cause))

    def history_closed_on(self, day):
        return self._query(super().history_closed_on(day))

    def unrecorded_anchors(self):
        return self._query(super().unrecorded_anchors())

    def latest_anchor_before(self, day):
        found = super().latest_anchor_before(day)
        self._query([found] if found else [])
        return found

    def first_history_day(self):
        self.reads.append("query")
        return super().first_history_day()


def test_the_reads_and_writes_of_a_batch_run_and_a_daily_run():
    """Beside table 4.8. A batch run that sends n entries, confirmed within its wait, before any
    day is anchored: 2n + 12 reads and n + 5 writes. A daily run with one day to anchor, V vote
    entries to close and L leaves: 3V + L + 21 reads and V + 8 writes (each closing transaction
    and the anchor's own read the registration first, C.7), and the day's report of suspicious
    votes before it (4.1.7): the newest anchor, the day's vote entries, and for each of their
    posts the post, its votes and each voter's account, here one vote by one account, so 1 + 4V
    reads, which table 4.8 does not count. Of those reads, table 4.10's figures
    take the newest anchor and the one a week before it (the wallet's days left; a batch run
    before the first anchor reads only the first) and, at the end, a page of the pending entries
    and their count (the backlog)."""
    chain, clock, store = FakeChain(), Clock(), CountingChainStore()
    client = make(chain, clock, store, sleep=lambda s: chain.mine(AT), chain_receipt_wait_s=180)
    first = checked(client)
    checked(client, "Buses are free from Monday.")
    store.reset()
    assert run(client, "batch")["processed"] == 2
    assert (len(store.reads), len(store.writes)) == (2 * 2 + 12, 2 + 5)
    store.reset()
    assert run(client, "batch")["processed"] == 0
    assert (len(store.reads), len(store.writes)) == (9, 2)

    clock.advance(days=1)
    run(client, "daily")  # day 1, so that day 2 has an anchor before it
    client.post(f"/posts/{first}/vote", json={"vote": "real"}, headers=auth("tok-alice"))
    checked(client, "Claim one.")
    run(client, "batch")
    clock.advance(days=1)
    store.reset()
    assert run(client, "daily")["processed"] == 1
    v, leaves = 1, 2  # the vote entry, closed by the run, and the day's first score
    report = 1 + 4 * v
    assert (len(store.reads), len(store.writes)) == (3 * v + leaves + 21 + report, v + 8)
