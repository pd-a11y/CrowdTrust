"""The audit trail after a database restore (system design 4.2.5, appendix C.8, table 4.14 R16),
on the in-process chain and the memory store: the restore drill as far as it runs without a cloud.

The database is put back to an earlier copy and the service records on a new contract from then
on. Each day has a tree of its own (figure 4.13), so the restored database anchors the days after
its last anchor from their own leaves, and nothing joins the two contracts (4.2.5.4): the
outsider's check reads one contract a run, the days before the backup against the old contract and
the new one from its first day. Checked here: what each contract receives; the outsider's check on
each contract, where an entry or a day's root recorded on the other is reported and fails nothing,
and an event missing from the contract its transaction went to fails; tools/lost_entries.py, which
lists the entries the restore lost from the old contract's events and the days whose root it
superseded; and the invariants a restore must not break (I1, I2, I6).

One fake node carries both contracts, so the wallet's nonces and the receipts are shared, as on
Sepolia: a transaction signed for a contract names it, each event keeps the contract it came from,
and the node says which contract a transaction went to. The memory store's collections are plain
dictionaries, so a copy of them is the backup.
"""

import contextlib
import copy
import io
import json
from dataclasses import asdict
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from backend.adapters.chain import ChainError, FakeChain
from backend.adapters.memory_store import MemoryStore
from backend.pipeline.audit import ZERO, leaf_hash, merkle_root
from backend.pipeline.verify import malaysian_day
from tools import admin, lost_entries
from tools import verify_audit as script

from .conftest import auth
from .invariants import SETTLED_BY_HAND, check_invariants
from .test_chain import Clock, checked, confirm, in_flight, make, run
from .test_removal import Reader

OLD, NEW = "0x" + "0a" * 20, "0x" + "0b" * 20
DAY_1, DAY_2, DAY_3, DAY_4 = "2026-11-07", "2026-11-08", "2026-11-09", "2026-11-10"


# ---- one node, two contracts


class Node(FakeChain):
    """A fake node that knows which contract each transaction was signed for: every broadcast is
    logged with its contract, every event it mines keeps it under `to`, and `sent_to` gives it
    for every transaction mined."""

    def __init__(self):
        super().__init__()
        self.sent: list[tuple[str, str]] = []
        self.to: dict[str, str] = {}

    def broadcast(self, raw: str) -> None:
        super().broadcast(raw)
        self.sent.append((json.loads(raw)["to"], raw))

    def mine(self, at: int) -> None:
        contract_of = {tx_hash: payload["to"] for tx_hash, payload in self.mempool.values()}
        first = len(self.events)
        super().mine(at)
        self.to.update(contract_of)
        for event in self.events[first:]:
            event["to"] = contract_of[event["tx_hash"]]

    def sent_to(self, tx_hash: str) -> str | None:
        self._fail()
        return self.to.get(tx_hash)


class Contract:
    """The service's chain client for one contract on the shared node: it signs for that
    contract and asks the node for everything else."""

    def __init__(self, node: Node, address: str):
        self.node, self.address = node, address

    def __getattr__(self, name):
        return getattr(self.node, name)

    def sign_batch(self, records, nonce, bump=0):
        payload = {"kind": "batch", "to": self.address, "records": [asdict(r) for r in records]}
        return self.node._sign(payload, nonce, bump)

    def sign_day(self, day, count, root, nonce, bump=0):
        payload = {"kind": "day", "to": self.address, "day": day, "count": count, "root": root}
        return self.node._sign(payload, nonce, bump)


class ContractEvents:
    """What a reader of one contract sees on the node: only that contract's events, and where
    any transaction went."""

    def __init__(self, node: Node, address: str):
        self.node, self.address = node, address

    @property
    def events(self) -> list[dict]:
        return [e for e in self.node.events if e["to"] == self.address]

    def sent_to(self, tx_hash: str) -> str | None:
        return self.node.sent_to(tx_hash)


def reader_of(node: Node, address: str) -> Reader:
    return Reader(ContractEvents(node, address))


def roots_on(node: Node, address: str) -> list[tuple]:
    """Each DayRecorded event of one contract as (day, count, root), in the contract's order."""
    events = reader_of(node, address).day_events()
    return [(e["day"], e["entryCount"], e["merkleRoot"]) for e in events]


# ---- the backup and the restore of the memory store


def backup(store: MemoryStore) -> dict[str, dict]:
    """A copy of every collection of the memory store: the backup of that moment."""
    return {
        name: copy.deepcopy(value) for name, value in vars(store).items() if type(value) is dict
    }


def restore(store: MemoryStore, copied: dict[str, dict]) -> None:
    """Puts every collection back as the copy holds it: the whole database, to one moment."""
    for name, value in copied.items():
        setattr(store, name, copy.deepcopy(value))


def drain(client, node: Node, clock: Clock) -> None:
    """Runs the batch job, each transaction confirmed before the next run, until nothing is
    pending, no root is unrecorded and nothing is in flight."""
    store = client.app.state.service.store
    for _ in range(30):
        run(client, "batch")
        if in_flight(client) is None and not store.count_pending():
            if not store.unrecorded_anchors():
                return
        confirm(node, int(clock.now.timestamp()) + 60)
    raise AssertionError("the chain jobs did not finish")


def daily(client, node: Node, clock: Clock) -> None:
    """A day has ended: the daily job anchors it, then the batch job records what is left."""
    run(client, "daily")
    confirm(node, int(clock.now.timestamp()) + 60)
    drain(client, node, clock)


def vote(client, post_id, choice, token):
    response = client.post(f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(token))
    assert response.status_code == 200, response.text


CHECKS_OF_DAY_3 = ("Rivers rise tonight.", "Trains stop at noon.", "Ferries run late.")


def drill(in_flight_at_backup: bool):
    """The sequence of the restore drill.

    Days 1 and 2 on the old contract: two posts checked, votes on both, every entry and both
    days' roots recorded. Day 3: three posts checked; the backup is taken before the batch run
    (nothing in flight) or after it (two of the three in flight, the third pending). Then, still
    on the old contract: the three recorded, a vote on day 3, day 3 anchored and its root
    recorded, and on day 4 a vote and a fourth post, whose entry is sent and mined once (in
    flight). The database is put back to the backup and the service records on the new contract.
    """
    node, clock, store = Node(), Clock(), MemoryStore()
    client = make(Contract(node, OLD), clock, store)
    buses, pasted = checked(client), checked(client, "Buses are free from Monday.")
    vote(client, buses, "real", "tok-alice")
    vote(client, buses, "real", "tok-bob")
    drain(client, node, clock)
    clock.advance(days=1)
    daily(client, node, clock)  # day 1
    vote(client, pasted, "fake", "tok-alice")
    clock.advance(days=1)
    daily(client, node, clock)  # day 2

    day_3 = [checked(client, text) for text in CHECKS_OF_DAY_3]
    if in_flight_at_backup:
        run(client, "batch")
    copied = backup(store)
    confirm(node, int(clock.now.timestamp()) + 60)
    drain(client, node, clock)
    vote(client, buses, "real", "tok-participant")
    clock.advance(days=1)
    daily(client, node, clock)  # day 3, recorded on the old contract only
    vote(client, pasted, "fake", "tok-bob")
    parks = checked(client, "Parks close at dusk.")
    run(client, "batch")
    node.mine(int(clock.now.timestamp()) + 60)  # one confirmation: still in flight
    assert in_flight(client) is not None

    restore(store, copied)
    client.app.state.service.recorder.chain = Contract(node, NEW)
    posts = {"buses": buses, "pasted": pasted, "day_3": day_3, "parks": parks}
    return client, node, clock, store, copied, posts


def go_on(client, node, clock, posts) -> int:
    """After the restore, on the new contract: on day 4 a vote and a new post; then day 4 ends
    and both jobs run until nothing is left. Returns how many broadcasts came before."""
    sent_before = len(node.sent)
    vote(client, posts["buses"], "real", "tok-participant")
    posts["schools"] = checked(client, "Schools open late on Friday.")
    drain(client, node, clock)
    clock.advance(days=1)
    daily(client, node, clock)  # days 3 and 4, on the new contract
    return sent_before


def scripted(module, argv, **injected):
    """A tool's main with what it printed."""
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = module.main(argv, **injected)
    return code, output.getvalue()


def fetcher(client):
    def fetch(path):
        response = client.get(path)
        return response.json() if response.status_code == 200 else None

    return fetch


def verify(client, node, post_id, contract, day):
    """tools/verify_audit.py for one post and one day, against one contract."""
    argv = [post_id, "--day", day, "--contract", contract]
    reader = reader_of(node, contract)
    return scripted(script, argv, fetch=fetcher(client), reader=reader, now=None)


def failed_steps(output: str) -> set[int]:
    """The steps with a failing finding in the script's output."""
    lines = [line.split() for line in output.splitlines() if line.startswith("step ")]
    return {int(words[1]) for words in lines if words[2] == "FAIL"}


# ---- the invariants a restore must not break (4.2.2)


def invariants_hold(store: MemoryStore, post_id: str) -> None:
    """I1: the score is the last entry's. I6: the closed entries are a prefix by seq and each
    entry's prev_hash is the hash of the one before. I2: each account's vote counts once."""
    entries = sorted(store.entries_of(post_id), key=lambda e: e.seq)
    assert store.get_post(post_id).score["trust_index"] == entries[-1].after
    assert [e.seq for e in entries] == list(range(1, len(entries) + 1))
    closed = [e.entry_hash is not None for e in entries]
    assert closed == sorted(closed, reverse=True)
    previous = ZERO
    for entry in entries:
        assert entry.prev_hash == previous
        previous = entry.entry_hash
    votes = store.votes_of_post(post_id)
    record = store.get_post(post_id)
    assert len({v.uid for v in votes}) == len(votes)
    assert record.real_votes == sum(v.choice == "real" for v in votes)
    assert record.fake_votes == sum(v.choice == "fake" for v in votes)


# ---- the sequence (D), in both variants


@pytest.mark.parametrize("in_flight_at_backup", [False, True])
def test_after_a_restore_the_new_contract_takes_every_entry_and_root_the_database_holds(
    in_flight_at_backup,
):
    """4.2.5: nothing new goes to the old contract after the restore, except that the
    transaction in flight in the backup is settled from its receipt there; every entry pending in
    the backup and every entry written after the restore goes to the new contract; the days the
    restored database anchors have their roots there, each the tree of the day's own leaves."""
    client, node, clock, store, _, posts = drill(in_flight_at_backup)
    flight = in_flight(client)  # the backup's
    flight_keys = {(k["post_id"], k["seq"]) for k in flight.entries} if flight else set()
    pending = {(e.post_id, e.seq) for e in store.pending_entries(100)}
    assert len(pending) == 3
    sent_before = go_on(client, node, clock, posts)

    assert {to for to, _ in node.sent[sent_before:]} == {NEW}
    new_hashes = {e["entryHash"] for e in reader_of(node, NEW).all_score_events()}
    for post_id, seq in pending - flight_keys:
        assert store.get_entry(post_id, seq).entry_hash in new_hashes
    for post_id in (posts["buses"], posts["schools"]):
        written_after = store.entries_of(post_id)[-1]
        assert written_after.day == DAY_4 and written_after.entry_hash in new_hashes
    assert bool(flight_keys) is in_flight_at_backup
    old_tx = {e["tx_hash"] for e in reader_of(node, OLD).all_score_events()}
    for post_id, seq in flight_keys:
        settled = store.get_entry(post_id, seq)
        assert settled.chain_status == "on_chain" and settled.tx_hash in old_tx
        assert settled.entry_hash not in new_hashes

    roots = reader_of(node, NEW).day_events()
    assert [(e["day"], e["entryCount"], e["merkleRoot"]) for e in roots] == [
        (20261109, len(CHECKS_OF_DAY_3), store.get_anchor(DAY_3).merkle_root),
        (20261110, store.get_anchor(DAY_4).entry_count, store.get_anchor(DAY_4).merkle_root),
    ]
    for day in (DAY_3, DAY_4):
        leaves = [leaf_hash(entry.entry_hash) for entry in store.history_closed_on(day)]
        anchor = store.get_anchor(day)
        assert (anchor.entry_count, anchor.merkle_root) == (len(leaves), merkle_root(leaves).hex())
    assert all(entry["chain_status"] == "on_chain" for entry in store.history.values())
    for post_id in (posts["buses"], posts["pasted"], *posts["day_3"], posts["schools"]):
        invariants_hold(store, post_id)
    assert store.get_post(posts["parks"]) is None
    assert check_invariants(store, SETTLED_BY_HAND) == []


@pytest.mark.parametrize("in_flight_at_backup", [False, True])
def test_the_outsiders_check_passes_on_each_contract_for_the_days_it_holds(in_flight_at_backup):
    """4.2.5.4: the check reads one contract a run. Against the old contract for the days before
    the backup and against the new one from its first day, the four steps pass for every post; an
    entry or a day's root recorded on the other contract is reported with that contract's
    address and fails nothing. Nothing joins the two contracts: the day the restore superseded
    fails against the old contract, whose root for it counts the entry the restore lost."""
    client, node, clock, store, _, posts = drill(in_flight_at_backup)
    go_on(client, node, clock, posts)
    for post_id in (posts["buses"], posts["pasted"], *posts["day_3"], posts["schools"]):
        for contract, day in ((OLD, DAY_1), (OLD, DAY_2), (NEW, DAY_3), (NEW, DAY_4)):
            code, output = verify(client, node, post_id, contract, day)
            assert code == 0, output

    code, output = verify(client, node, posts["buses"], OLD, DAY_2)
    last = store.entries_of(posts["buses"])[-1]
    assert f"step 2 ok   seq {last.seq}: recorded on another contract, {NEW}" in output
    assert "restore" not in output and output.endswith("PASS: every step checks out\n")
    code, output = verify(client, node, posts["buses"], NEW, DAY_2)
    assert code == 0, output
    assert f"step 2 ok   seq 1: recorded on another contract, {OLD}" in output
    assert f"step 4 ok   {DAY_2}: recorded on another contract, {OLD}" in output

    code, output = verify(client, node, posts["buses"], OLD, DAY_3)
    assert code == 1 and failed_steps(output) == {4}, output
    assert f"step 4 FAIL {DAY_3}: the chain's root differs" in output


def test_an_event_missing_from_the_contract_its_transaction_went_to_fails():
    """4.2.5.4: for an entry or a day's root whose event the contract does not hold, the script
    asks the node where its transaction went. Only a transaction the node places on another
    contract is reported and passes: one the node does not know, or one sent to this contract
    without its event, fails step 2 for an entry and step 4 for a day."""
    client, node, clock, store, _, posts = drill(in_flight_at_backup=False)
    go_on(client, node, clock, posts)
    buses = posts["buses"]
    last = store.entries_of(buses)[-1]
    assert node.sent_to(last.tx_hash) == NEW
    missing = f"step 2 FAIL seq {last.seq}: no ScoreRecorded event on this contract"

    # A transaction the node does not know.
    key = f"{buses}__{last.seq}"
    store.history[key]["tx_hash"] = "0x" + "99" * 32
    code, output = verify(client, node, buses, OLD, DAY_2)
    assert code == 1 and failed_steps(output) == {2} and missing in output, output
    store.history[key]["tx_hash"] = last.tx_hash
    assert verify(client, node, buses, OLD, DAY_2)[0] == 0

    # Sent to this contract, without its event there.
    node.events = [e for e in node.events if e.get("entryHash") != last.entry_hash]
    code, output = verify(client, node, buses, NEW, DAY_3)
    assert code == 1 and failed_steps(output) == {2} and missing in output, output

    # A day's root sent to this contract, without its DayRecorded there.
    assert verify(client, node, posts["schools"], NEW, DAY_4)[0] == 0
    node.events = [e for e in node.events if (e["to"], e.get("day")) != (NEW, 20261110)]
    code, output = verify(client, node, posts["schools"], NEW, DAY_4)
    assert code == 1 and failed_steps(output) == {4}, output
    assert f"step 4 FAIL {DAY_4}: no DayRecorded event on this contract" in output


def test_a_second_root_for_the_day_on_the_contract_fails_step_four():
    """The script reads every DayRecorded the contract holds for the day: the service records a
    day's root once on a contract, so a second one fails step 4 even after the day's own root."""
    client, node, clock, store, _, posts = drill(in_flight_at_backup=False)
    go_on(client, node, clock, posts)
    assert verify(client, node, posts["schools"], NEW, DAY_4)[0] == 0
    [own] = [e for e in node.events if (e["to"], e.get("day")) == (NEW, 20261110)]
    node.events.append({**own, "merkleRoot": "0x" + "ee" * 32})
    code, output = verify(client, node, posts["schools"], NEW, DAY_4)
    assert code == 1 and failed_steps(output) == {4}, output
    assert (
        f"step 4 FAIL {DAY_4}: this contract holds 2 roots for the day, and the service records one"
        in output
    )
    assert f"step 4 ok   {DAY_4}: the chain's root matches" in output
    assert f"step 4 FAIL {DAY_4}: the chain's root differs" in output


def test_lost_entries_lists_what_the_old_contract_holds_and_the_database_lost():
    """4.2.5, the third layer: the tool lists exactly the entries recorded on the old contract
    after the backup, with the totals their events carry, and the day whose root the new contract
    holds instead, each day compared with that day's anchor alone. Here every entry the backup
    holds is closed and day 3 lost an entry, so the run before the jobs go on and the run after
    list the same entries and the same day: the database has no anchor of day 3 at first, and
    then one with the day's leaves without the lost entry. It names no first day: the new
    contract is checked from its first DayRecorded."""
    client, node, clock, store, copied, posts = drill(in_flight_at_backup=False)
    service = client.app.state.service
    argv = ["--contract", OLD, "--since", DAY_3]
    code, output = scripted(lost_entries, argv, service=service, reader=reader_of(node, OLD))
    assert code == 0, output
    lines = output.splitlines()
    lost = lines[1 : lines.index("2 entries lost.")]
    buses_key = store.entries_of(posts["buses"])[0].post_key
    held = {e["entry_hash"] for e in copied["history"].values()}
    on_old = [e for e in reader_of(node, OLD).all_score_events() if e["entryHash"] not in held]
    assert len(on_old) == len(lost) == 2
    for line, event in zip(lost, on_old, strict=True):
        assert event["tx_hash"] in line and event["postKey"] in line
    votes, parks = lost
    assert votes.startswith(f"{DAY_3}  ") and buses_key in votes
    assert "real 3  fake 0  votes" in votes
    assert parks.startswith(f"{DAY_4}  ") and "real 0  fake 0  first_check" in parks
    superseded = lines[lines.index("Days whose root the new contract will hold instead:") + 1]
    assert superseded.startswith(f"{DAY_3}  count 4,") and "no anchor of the day" in superseded
    assert "1 days superseded." in lines
    assert lines[-1] == "(nothing written)" and not [line for line in lines if "first day" in line]

    # An earlier --since: the entries of the days after it that the database still holds are
    # found under their own days, and are not losses.
    earlier = ["--contract", OLD, "--since", DAY_2]
    code, output = scripted(lost_entries, earlier, service=service, reader=reader_of(node, OLD))
    assert code == 0 and output.splitlines()[1:3] == lost and "2 entries lost." in output

    # The jobs have run again and the new contract holds days 3 and 4: the same entries and day.
    go_on(client, node, clock, posts)
    code, output = scripted(lost_entries, argv, service=service, reader=reader_of(node, OLD))
    again = output.splitlines()
    assert code == 0 and again[1 : again.index("2 entries lost.")] == lost
    superseded = again[again.index("Days whose root the new contract will hold instead:") + 1]
    count = len(CHECKS_OF_DAY_3)
    assert superseded.startswith(f"{DAY_3}  count 4,")
    assert superseded.endswith(f"(the database's anchor: count {count})")
    assert "1 days superseded." in again


def test_before_the_jobs_run_again_the_lists_can_hold_more_and_then_only_shrink():
    """The backup holds day 1's votes entry open, and no anchor. Before the jobs go on, the tool
    lists that entry, whose closed hash the old contract holds, and both days the old contract
    anchored after the backup, day 2 a day without entries. The restored daily job closes the
    entry to the same hash, since the closing time is not hashed, and anchors both days from the
    same leaves: the run after lists nothing, and the old contract's roots of both days still
    pass step 4, since a day the restore did not change has the same root on both contracts."""
    node, clock, store = Node(), Clock(), MemoryStore()
    client = make(Contract(node, OLD), clock, store)
    buses = checked(client)
    vote(client, buses, "real", "tok-alice")  # day 1's votes entry, open in the backup
    copied = backup(store)
    drain(client, node, clock)
    clock.advance(days=1)
    daily(client, node, clock)  # day 1: the votes entry closed, recorded on the old contract
    clock.advance(days=1)
    daily(client, node, clock)  # day 2: no entry, 0 and the empty tree's root
    assert [(day, count) for day, count, _ in roots_on(node, OLD)] == [(20261107, 2), (20261108, 0)]
    restore(store, copied)
    client.app.state.service.recorder.chain = Contract(node, NEW)
    service = client.app.state.service
    argv = ["--contract", OLD, "--since", DAY_1]

    code, output = scripted(lost_entries, argv, service=service, reader=reader_of(node, OLD))
    lines = output.splitlines()
    assert code == 0 and "1 entries lost." in lines and "2 days superseded." in lines
    [lost] = lines[1 : lines.index("1 entries lost.")]
    assert lost.startswith(f"{DAY_1}  ") and "real 1  fake 0  votes" in lost
    days = lines[lines.index("Days whose root the new contract will hold instead:") + 1 : -2]
    assert [line.split("  ")[0] for line in days] == [DAY_1, DAY_2]
    assert all(line.endswith("(the database has no anchor of the day)") for line in days)

    daily(client, node, clock)  # the restored service anchors days 1 and 2, on the new contract
    assert roots_on(node, NEW) == roots_on(node, OLD)
    code, output = scripted(lost_entries, argv, service=service, reader=reader_of(node, OLD))
    assert code == 0 and "0 entries lost." in output and "0 days superseded." in output
    for day in (DAY_1, DAY_2):
        code, output = verify(client, node, buses, OLD, day)
        assert code == 0, output


def test_lost_entries_reports_none_for_a_restore_without_loss():
    """A backup taken after the last run: put back, it holds every entry and root the old
    contract has, so nothing is lost and no day superseded."""
    node, clock, store = Node(), Clock(), MemoryStore()
    client = make(Contract(node, OLD), clock, store)
    checked(client)
    clock.advance(days=1)
    daily(client, node, clock)
    restore(store, backup(store))
    service = client.app.state.service
    argv = ["--contract", OLD, "--since", DAY_1]
    code, output = scripted(lost_entries, argv, service=service, reader=reader_of(node, OLD))
    assert code == 0
    assert "0 entries lost." in output and "0 days superseded." in output


def test_a_root_the_backup_held_unsent_goes_to_the_new_contract_which_is_checked_from_it():
    """The chain could not be reached when day 2 ended: the day was anchored, its root was not
    sent, and the backup holds it so. After the restore that root goes to the new contract, which
    therefore holds day 2 and is checked from it; the old contract holds day 1 alone. The tool
    finds nothing lost and no day superseded, and the check passes on each contract, a day the
    other one holds reported as recorded there."""
    node, clock, store = Node(), Clock(), MemoryStore()
    client = make(Contract(node, OLD), clock, store)
    buses = checked(client)
    drain(client, node, clock)
    clock.advance(days=1)
    daily(client, node, clock)  # day 1, on the old contract
    vote(client, buses, "real", "tok-alice")
    clock.advance(days=1)
    node.mode = "error"
    run(client, "daily")  # day 2 is anchored; the node does not answer, so nothing is signed
    assert [anchor.day for anchor in store.unrecorded_anchors()] == [DAY_2]
    restore(store, backup(store))
    node.mode = "ok"
    client.app.state.service.recorder.chain = Contract(node, NEW)
    drain(client, node, clock)
    clock.advance(days=1)
    daily(client, node, clock)  # day 3
    assert [e["day"] for e in reader_of(node, OLD).day_events()] == [20261107]
    assert [e["day"] for e in reader_of(node, NEW).day_events()] == [20261108, 20261109]

    service = client.app.state.service
    argv = ["--contract", OLD, "--since", DAY_2]
    code, output = scripted(lost_entries, argv, service=service, reader=reader_of(node, OLD))
    assert code == 0 and "0 entries lost." in output and "0 days superseded." in output
    for contract, day in ((OLD, DAY_1), (NEW, DAY_2), (NEW, DAY_3)):
        code, output = verify(client, node, buses, contract, day)
        assert code == 0, output
    code, output = verify(client, node, buses, OLD, DAY_2)
    assert code == 0 and f"step 4 ok   {DAY_2}: recorded on another contract, {NEW}" in output


def test_a_day_the_restored_database_has_not_anchored_is_superseded():
    """A backup from before the first day was anchored: the old contract's one root is of a day
    the restored database has no anchor of, so the new contract will hold that day instead."""
    node, clock, store = Node(), Clock(), MemoryStore()
    client = make(Contract(node, OLD), clock, store)
    checked(client)
    copied = backup(store)
    drain(client, node, clock)
    clock.advance(days=1)
    daily(client, node, clock)  # day 1's root, on the old contract
    restore(store, copied)
    service = client.app.state.service
    argv = ["--contract", OLD, "--since", DAY_1]
    code, output = scripted(lost_entries, argv, service=service, reader=reader_of(node, OLD))
    lines = output.splitlines()
    assert code == 0 and "0 entries lost." in lines and "1 days superseded." in lines
    [superseded] = [line for line in lines if line.startswith(f"{DAY_1}  count 1,")]
    assert superseded.endswith("(the database has no anchor of the day)")


class Anchors:
    """A store that holds day anchors and nothing else."""

    def __init__(self, **anchors):
        self.anchors = anchors

    def get_anchor(self, day):
        return self.anchors.get(day)


def test_a_day_is_superseded_when_its_root_differs_even_with_the_same_count():
    """After a restore a day can close with as many leaves as it had and other ones: the count
    is the old contract's, the root is not, and the day is superseded. Each day is compared with
    its own anchor, whatever the days around it hold."""
    store = Anchors(
        **{
            DAY_1: SimpleNamespace(entry_count=2, merkle_root="aa" * 32),
            DAY_2: SimpleNamespace(entry_count=5, merkle_root="bb" * 32),
            DAY_3: SimpleNamespace(entry_count=1, merkle_root="dd" * 32),
        }
    )
    on_the_contract = [
        {"day": 20261107, "entryCount": 2, "merkleRoot": "aa" * 32},
        {"day": 20261108, "entryCount": 5, "merkleRoot": "cc" * 32},
        {"day": 20261109, "entryCount": 1, "merkleRoot": "dd" * 32},
    ]
    [superseded] = lost_entries.superseded_days(store, on_the_contract, DAY_1)
    assert superseded.startswith(f"{DAY_2}  count 5")


def test_an_erased_posts_tombstones_count_as_held_and_the_tool_writes_nothing():
    """An erased post's entries are tombstones that keep their hashes (C.3): its events are not
    lost entries. The tool reads only: every collection is the same afterwards."""
    node, clock, store = Node(), Clock(), MemoryStore()
    client = make(Contract(node, OLD), clock, store)
    pasted = checked(client, "Buses are free from Monday.")
    checked(client)
    clock.advance(days=1)
    daily(client, node, clock)
    client.app.state.service.erase_post(pasted)
    assert store.entries_of(pasted) == []
    before = backup(store)
    argv = ["--contract", OLD, "--since", DAY_1]
    service = client.app.state.service
    code, output = scripted(lost_entries, argv, service=service, reader=reader_of(node, OLD))
    assert code == 0 and "0 entries lost." in output, output
    assert backup(store) == before


def test_lost_entries_refuses_an_environment_that_is_not_productions(tmp_path, monkeypatch, capsys):
    """Exit 2, as the other tools: an env file that does not name production's Firestore, or
    no RPC node to read the old contract from."""
    monkeypatch.setenv("CROWDTRUST_STORE", "memory")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
    env = tmp_path / "prod.env"
    env.write_text("CROWDTRUST_STORE=memory\n", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        lost_entries.main(
            ["--env", str(env), "--contract", OLD, "--from-block", "0", "--since", DAY_1]
        )
    assert stopped.value.code == admin.NOT_PRODUCTION

    monkeypatch.delenv("CHAIN_RPC_URL", raising=False)
    service = make().app.state.service
    capsys.readouterr()
    with pytest.raises(SystemExit) as stopped:
        lost_entries.main(
            ["--contract", OLD, "--from-block", "0", "--since", DAY_1], service=service
        )
    assert stopped.value.code == admin.NOT_PRODUCTION
    assert "CHAIN_RPC_URL" in capsys.readouterr().err

    # A node is named, and --contract is not an address.
    monkeypatch.setenv("CHAIN_RPC_URL", "http://127.0.0.1:9")
    with pytest.raises(SystemExit) as stopped:
        lost_entries.main(
            ["--contract", "0xOld", "--from-block", "0", "--since", DAY_1], service=service
        )
    assert stopped.value.code == admin.NOT_PRODUCTION
    assert "'0xOld' is not a contract's address" in capsys.readouterr().err


class Unreachable:
    """A reader whose node answers the first question and not the second."""

    def all_score_events(self):
        return []

    def day_events(self):
        raise ChainError("the RPC provider did not answer")


def test_a_contract_that_cannot_be_read_is_exit_1_with_nothing_reported(capsys):
    """Not a traceback, and not half a report: both reads come before the first line."""
    service = make().app.state.service
    argv = ["--contract", OLD, "--since", DAY_1]
    assert lost_entries.main(argv, service=service, reader=Unreachable()) == 1
    printed = capsys.readouterr()
    assert printed.out == ""
    assert "could not be read" in printed.err and "nothing reported" in printed.err


def test_an_events_day_is_the_malaysian_day_of_its_time():
    """An event carries no day of its own. 16:00 UTC is midnight in Malaysia: the next day
    begins there, and the database keeps the entry under that day."""
    last_second = int(datetime(2026, 11, 7, 15, 59, 59, tzinfo=UTC).timestamp())
    assert malaysian_day(last_second) == DAY_1
    assert malaysian_day(last_second + 1) == DAY_2


# ---- the outsider's check takes one contract (B)


@pytest.mark.parametrize(
    "contracts",
    [
        [],  # no contract
        [OLD, NEW],  # two contracts: one a run
        [OLD, OLD],  # the same one twice
        [f"{NEW}@{DAY_3}"],  # a contract with its first day, as the script once took it
        ["0xA"],  # not an address
        [OLD[:-1]],  # a digit short
        ["0x" + "0g" * 20],  # not hex
    ],
)
def test_no_contract_more_than_one_or_one_that_is_no_address_is_a_usage_error(contracts, capsys):
    argv = ["x:1845000000000000000"]
    for contract in contracts:
        argv += ["--contract", contract]
    with pytest.raises(SystemExit) as stopped:
        script.main(argv, fetch=lambda path: None, reader=reader_of(Node(), OLD))
    assert stopped.value.code == 2
    assert "error:" in capsys.readouterr().err


def test_the_contract_is_taken_in_any_case_and_compared_in_lowercase():
    """A checksummed address, as explorers show it, names the same contract as its lowercase
    form, the form the node gives for where a transaction went."""
    mixed = "0x" + "0A" * 20
    assert script.a_contract(mixed) == OLD
    with pytest.raises(SystemExit, match="no history"):
        script.main(["x:1", "--contract", mixed], fetch=lambda path: None, reader=Node())
