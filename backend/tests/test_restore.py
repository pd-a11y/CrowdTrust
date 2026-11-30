"""The audit trail after a database restore (system design 4.2.5, appendix C.8, table 4.14 R16),
on the in-process chain and the memory store: the restore drill as far as it runs without a cloud.

The database is put back to an earlier copy and the service records on a new contract from then
on. The Merkle log is not restarted: it goes on from the last anchor the restored database holds.
The new contract's first day is the day after the last one on which the old contract's root and
the database's anchor agree. Checked here: what each contract
receives; the outsider's check (4.1.8) across both contracts, and its failure with either alone;
tools/lost_entries.py, which lists the entries the restore lost from the old contract's events;
and the invariants a restore must not break (I1, I2, I6).

One fake node carries both contracts, so the wallet's nonces and the receipts are shared, as on
Sepolia: a transaction signed for a contract names it, and each event keeps the contract it came
from. The memory store's collections are plain dictionaries, so a copy of them is the backup.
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
from backend.pipeline.audit import ZERO
from backend.pipeline.verify import (
    Segment,
    lost_after_restore,
    malaysian_day,
    roots_by_segment,
    segment_of,
    superseded_roots,
)
from tools import admin, lost_entries
from tools import verify_audit as script

from .conftest import auth
from .invariants import SETTLED_BY_HAND, check_invariants
from .test_chain import Clock, checked, confirm, in_flight, make, run
from .test_removal import Reader

OLD, NEW = "0xA", "0xB"
DAY_1, DAY_2, DAY_3, DAY_4 = "2026-11-07", "2026-11-08", "2026-11-09", "2026-11-10"


# ---- one node, two contracts


class Node(FakeChain):
    """A fake node that knows which contract each transaction was signed for: every broadcast is
    logged with its contract, and every event it mines keeps it under `to`."""

    def __init__(self):
        super().__init__()
        self.sent: list[tuple[str, str]] = []

    def broadcast(self, raw: str) -> None:
        super().broadcast(raw)
        self.sent.append((json.loads(raw)["to"], raw))

    def mine(self, at: int) -> None:
        contract_of = {tx_hash: payload["to"] for tx_hash, payload in self.mempool.values()}
        first = len(self.events)
        super().mine(at)
        for event in self.events[first:]:
            event["to"] = contract_of[event["tx_hash"]]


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
    """What a reader of one contract sees on the node: only that contract's events."""

    def __init__(self, node: Node, address: str):
        self.node, self.address = node, address

    @property
    def events(self) -> list[dict]:
        return [e for e in self.node.events if e["to"] == self.address]


def reader_of(node: Node, address: str) -> Reader:
    return Reader(ContractEvents(node, address))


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


def verify(client, node, post_id, contracts, day=DAY_4):
    """tools/verify_audit.py for one post up to `day`, with these --contract values."""
    argv = [post_id, "--day", day]
    for contract in contracts:
        argv += ["--contract", contract]
    readers = {address: reader_of(node, address) for address in (OLD, NEW)}
    return scripted(script, argv, fetch=fetcher(client), readers=readers, now=None)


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
    the backup and every entry written after the restore goes to the new contract; the days from
    the new contract's first day on have their roots there, the log's count going on from the
    backup's last anchor."""
    client, node, clock, store, copied, posts = drill(in_flight_at_backup)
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
    assert [(e["day"], e["entryCount"]) for e in roots] == [
        (20261109, store.get_anchor(DAY_3).entry_count),
        (20261110, store.get_anchor(DAY_4).entry_count),
    ]
    assert store.get_anchor(DAY_3).leaves_before == copied["day_anchors"][DAY_2]["entry_count"]
    assert all(entry["chain_status"] == "on_chain" for entry in store.history.values())
    for post_id in (posts["buses"], posts["pasted"], *posts["day_3"], posts["schools"]):
        invariants_hold(store, post_id)
    assert store.get_post(posts["parks"]) is None
    assert check_invariants(store, SETTLED_BY_HAND) == []


@pytest.mark.parametrize("in_flight_at_backup", [False, True])
def test_the_outsiders_check_passes_with_both_contracts_and_fails_with_either_alone(
    in_flight_at_backup,
):
    """4.1.8 after a restore: with the old contract and the new one from its first day, the four
    steps pass for each post, and what the old contract holds from that day on is printed (the
    lost entry, the superseded root) without failing anything; with one contract, the entries
    and days the other holds fail steps 2 and 4."""
    client, node, clock, store, _, posts = drill(in_flight_at_backup)
    go_on(client, node, clock, posts)
    both = [OLD, f"{NEW}@{DAY_3}"]
    for post_id in (posts["buses"], posts["pasted"], posts["schools"]):
        code, output = verify(client, node, post_id, both)
        assert code == 0, output
    code, output = verify(client, node, posts["buses"], both)
    notes = [line for line in output.splitlines() if line.startswith("restore: ")]
    assert len(notes) == 2, output
    assert "no longer in the history" in notes[0] and notes[0].startswith(f"restore: {DAY_3}")
    assert notes[1] == f"restore: {DAY_3}: the root on {OLD} was superseded by the restore"
    assert output.endswith("PASS: every step checks out\n")

    for alone in ([OLD], [NEW]):
        code, output = verify(client, node, posts["buses"], alone)
        assert code == 1 and failed_steps(output) == {2, 4}, output


def test_lost_entries_lists_what_the_old_contract_holds_and_the_database_lost():
    """4.2.5, the third layer: the tool lists exactly the entries recorded on the old contract
    after the backup, with the totals their events carry; the day whose root the new contract
    holds instead; and the new contract's first day, here the day after the backup's last
    anchor. Run before the jobs go on or after, it says the same."""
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
    assert superseded.startswith(f"{DAY_3}  count ") and "no anchor of the day" in superseded
    assert "1 days superseded." in lines
    assert f"The new contract's first day: {DAY_3}" in lines

    # An earlier --since: the entries of the days after it that the database still holds are
    # found under their own days, and are not losses.
    earlier = ["--contract", OLD, "--since", DAY_2]
    code, output = scripted(lost_entries, earlier, service=service, reader=reader_of(node, OLD))
    assert code == 0 and output.splitlines()[1:3] == lost and "2 entries lost." in output

    # The jobs have run again and the new contract holds days 3 and 4: the same answers.
    go_on(client, node, clock, posts)
    code, output = scripted(lost_entries, argv, service=service, reader=reader_of(node, OLD))
    again = output.splitlines()
    assert code == 0 and again[1 : again.index("2 entries lost.")] == lost
    assert "1 days superseded." in again
    assert f"The new contract's first day: {DAY_3}" in again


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
    assert f"The new contract's first day: {DAY_2}" in output


def test_a_root_the_backup_held_unsent_goes_to_the_new_contract_and_moves_its_first_day():
    """The chain could not be reached when day 2 ended: the day was anchored, its root was not
    sent, and the backup holds it so. After the restore that root goes to the new contract,
    whose first day is therefore day 2, not the day after the backup's last anchor. The tool
    says day 2; the outsider's check passes with it, and with the day after it fails on day 2,
    whose root the old contract never held."""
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
    assert code == 0 and f"The new contract's first day: {DAY_2}" in output.splitlines()
    assert "0 entries lost." in output and "0 days superseded." in output
    code, output = verify(client, node, buses, [OLD, f"{NEW}@{DAY_2}"], day=DAY_3)
    assert code == 0, output
    code, output = verify(client, node, buses, [OLD, f"{NEW}@{DAY_3}"], day=DAY_3)
    assert code == 1 and failed_steps(output) == {4}, output


def test_with_no_days_root_in_common_the_new_contract_takes_the_old_ones_place():
    """A backup from before the first day was anchored: the old contract's one root is of a
    day the restored database has not anchored, so no day is the old contract's own."""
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
    assert "The new contract takes the old one's place: they agree on no day's root." in lines


class Anchors:
    """A store that holds day anchors and nothing else."""

    def __init__(self, **anchors):
        self.anchors = anchors

    def get_anchor(self, day):
        return self.anchors.get(day)


def test_a_day_is_the_old_contracts_only_when_count_and_root_are_both_the_same():
    """After a restore a day can close with as many leaves as it had and other ones: the count
    is the old contract's, the root is not, and the day is the new contract's."""
    store = Anchors(
        **{
            DAY_1: SimpleNamespace(entry_count=2, merkle_root="aa" * 32),
            DAY_2: SimpleNamespace(entry_count=5, merkle_root="bb" * 32),
        }
    )
    on_the_contract = [
        {"day": 20261107, "entryCount": 2, "merkleRoot": "aa" * 32},
        {"day": 20261108, "entryCount": 5, "merkleRoot": "cc" * 32},
    ]
    assert lost_entries.first_new_day(store, on_the_contract) == DAY_2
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


# ---- the outsider's check with more than one contract (B)


def test_one_contract_or_several_with_their_first_days_are_the_arguments():
    assert script.contract_argument(OLD) == Segment(OLD)
    assert script.contract_argument(f"{NEW}@{DAY_3}") == Segment(NEW, DAY_3)
    assert script.order_problem([Segment(OLD)]) is None
    assert script.order_problem([Segment(OLD), Segment(NEW, DAY_3), Segment("0xC", DAY_4)]) is None


@pytest.mark.parametrize(
    "contracts",
    [
        [OLD, NEW],  # a later contract without its first day
        [f"{OLD}@{DAY_1}", f"{NEW}@{DAY_3}"],  # the first contract with a day
        [OLD, f"{NEW}@{DAY_3}", f"0xC@{DAY_2}"],  # days out of order
        [OLD, f"{NEW}@{DAY_3}", f"0xC@{DAY_3}"],  # the same day twice
        [OLD, f"{NEW}@2026-11-9"],  # a malformed day
        [OLD, f"{NEW}@20261109"],
        [OLD, f"{NEW}@"],
        [OLD, f"@{DAY_3}"],  # no address
        [OLD, f"{OLD}@{DAY_3}"],  # one contract named twice
        [OLD, f"{NEW}@{DAY_2}", f"0xb@{DAY_3}"],  # the same, in another case
    ],
)
def test_contracts_out_of_order_or_a_malformed_day_are_usage_errors(contracts, capsys):
    argv = ["x:1845000000000000000"]
    for contract in contracts:
        argv += ["--contract", contract]
    with pytest.raises(SystemExit) as stopped:
        script.main(argv, fetch=lambda path: None, readers={})
    assert stopped.value.code == 2
    assert "error:" in capsys.readouterr().err


def day_event(day: int, count: int) -> dict:
    return {"event": "DayRecorded", "day": day, "entryCount": count, "merkleRoot": "00" * 32}


def test_each_day_takes_its_root_from_the_contract_whose_segment_covers_it():
    segments = [Segment(OLD), Segment(NEW, DAY_3)]
    assert [segment_of(segments, d) for d in (DAY_1, DAY_2, DAY_3, DAY_4)] == [0, 0, 1, 1]
    old = [day_event(20261107, 3), day_event(20261108, 4), day_event(20261109, 6)]
    new = [day_event(20261109, 5), day_event(20261110, 7)]
    chosen = roots_by_segment(segments, [old, new])
    assert {day: e["entryCount"] for day, e in chosen.items()} == {
        DAY_1: 3,
        DAY_2: 4,
        DAY_3: 5,
        DAY_4: 7,
    }
    assert superseded_roots(segments, [old, new]) == [
        f"{DAY_3}: the root on {OLD} was superseded by the restore"
    ]
    assert superseded_roots([Segment(OLD)], [old]) == []


def score_event(at: int, entry_hash: str) -> dict:
    return {"event": "ScoreRecorded", "at": at, "entryHash": entry_hash}


def test_an_old_contracts_event_after_the_new_ones_first_day_and_in_no_entry_is_reported():
    segments = [Segment(OLD), Segment(NEW, DAY_3)]
    history = {"entries": [{"entry_hash": "aa" * 32}, {"entry_hash": None}]}
    # 00:30 in Kuala Lumpur on day 3, and one hour before it, on day 2.
    early_day_3 = int(datetime(2026, 11, 8, 16, 30, tzinfo=UTC).timestamp())
    late_day_2 = early_day_3 - 3600
    old = [
        score_event(late_day_2, "bb" * 32),  # before the new contract: no note
        score_event(early_day_3, "aa" * 32),  # in the history: no note
        score_event(early_day_3, "cc" * 32),  # lost
    ]
    new = [score_event(early_day_3, "dd" * 32)]  # on the last contract: never a note
    notes = lost_after_restore(segments, [old, new], history)
    assert notes == [
        f"{DAY_3}: the entry {'cc' * 32} on {OLD} was recorded before the restore; "
        "no longer in the history"
    ]
    assert lost_after_restore([Segment(OLD)], [old], history) == []


def test_an_entry_on_neither_contract_or_a_day_from_the_wrong_one_fails():
    """Step 2 fails for an entry marked on_chain whose event neither contract holds; step 4
    fails when the new contract's first day is given too late, so a day is checked against the
    old contract's superseded root."""
    client, node, clock, store, _, posts = drill(in_flight_at_backup=False)
    go_on(client, node, clock, posts)
    late_start = verify(client, node, posts["buses"], [OLD, f"{NEW}@{DAY_4}"])
    assert late_start[0] == 1 and failed_steps(late_start[1]) == {4}, late_start[1]
    assert f"step 4 FAIL {DAY_3}: the chain's root differs" in late_start[1]

    last = store.entries_of(posts["buses"])[-1]
    node.events = [e for e in node.events if e.get("entryHash") != last.entry_hash]
    code, output = verify(client, node, posts["buses"], [OLD, f"{NEW}@{DAY_3}"])
    assert code == 1 and failed_steps(output) == {2}, output
    assert f"step 2 FAIL seq {last.seq}: no ScoreRecorded event on the chain" in output
