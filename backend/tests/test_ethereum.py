"""The Ethereum client against the compiled CrowdTrustAudit on an in-process chain (eth-tester):
the two functions emit what they were given, only the recorder may call them, a transaction is
mined and read back, fees rise on a bump, and the service's jobs and the outsider's check run end
to end on the real client (4.3, the audit's acceptance test on a test chain)."""

from itertools import pairwise
from types import SimpleNamespace

import pytest

from backend.adapters.chain import ChainError, Record
from backend.adapters.memory_store import MemoryStore
from backend.pipeline.audit import EMPTY_ROOT
from backend.pipeline.verify import check_days, check_history, passed

from .test_chain import (
    DAY_1,
    DAY_2,
    Clock,
    by_day,
    four_steps_pass_and_fail_on_tampering,
    run,
    two_days,
)

pytest.importorskip("eth_tester")

RECORDER_KEY = "0x" + "11" * 32
STRANGER_KEY = "0x" + "22" * 32


@pytest.fixture
def chain():
    from eth_account import Account
    from web3 import EthereumTesterProvider, Web3

    from backend.adapters.ethereum import EthereumChain, load_artifact

    w3 = Web3(EthereumTesterProvider())
    funder = w3.eth.accounts[0]
    for key in (RECORDER_KEY, STRANGER_KEY):
        address = Account.from_key(key).address
        w3.eth.send_transaction({"from": funder, "to": address, "value": w3.to_wei(5, "ether")})
    artifact = load_artifact()
    factory = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
    recorder = Account.from_key(RECORDER_KEY).address
    deployed = factory.constructor(recorder).transact({"from": funder})
    address = w3.eth.get_transaction_receipt(deployed)["contractAddress"]
    client = EthereumChain("", w3.eth.chain_id, address, RECORDER_KEY, w3=w3, abi=artifact["abi"])
    client.stranger = EthereumChain(
        "", w3.eth.chain_id, address, STRANGER_KEY, w3=w3, abi=artifact["abi"]
    )
    client.reader = EthereumChain("", w3.eth.chain_id, address, None, w3=w3, abi=artifact["abi"])
    return client


RECORDS = [
    Record("ab" * 32, 51, 48, 3, 1, 2, 1792324800, "cd" * 32),
    Record("ef" * 32, 10, 21, 0, 0, 3, 1792324801, "01" * 32),
]


def test_a_batch_and_a_day_are_recorded_as_given_and_read_back(chain):
    nonce = chain.nonce()
    signed = chain.sign_batch(RECORDS, nonce)
    assert signed.tx_hash.startswith("0x") and len(signed.tx_hash) == 66 and signed.nonce == nonce
    chain.broadcast(signed.raw)
    receipt = chain.receipt(signed.tx_hash)
    assert receipt is not None and receipt.ok and receipt.block_time > 0
    day = chain.sign_day(20261107, 2, EMPTY_ROOT.hex(), chain.nonce())
    chain.broadcast(day.raw)
    assert chain.receipt(day.tx_hash).ok

    events = chain.reader.score_events("ab" * 32)
    assert len(events) == 1 and events[0]["tx_hash"] == signed.tx_hash
    assert {k: events[0][k] for k in ("postKey", "trustIndex", "machineScore", "realVotes")} == {
        "postKey": "ab" * 32,
        "trustIndex": 51,
        "machineScore": 48,
        "realVotes": 3,
    }
    assert (events[0]["fakeVotes"], events[0]["cause"], events[0]["at"]) == (1, 2, 1792324800)
    assert events[0]["entryHash"] == "cd" * 32
    assert len(chain.reader.score_events("ef" * 32)) == 1
    every = chain.reader.all_score_events()
    assert [e["entryHash"] for e in every] == ["cd" * 32, "01" * 32]
    assert all(e["tx_hash"] == signed.tx_hash for e in every)
    [recorded] = chain.reader.day_events()
    assert (recorded["day"], recorded["entryCount"], recorded["merkleRoot"]) == (
        20261107,
        2,
        EMPTY_ROOT.hex(),
    )
    assert chain.receipt("0x" + "00" * 32) is None
    assert chain.balance_wei() > 0


def test_only_the_recorder_may_write(chain):
    with pytest.raises(ChainError, match="not the recorder"):
        chain.stranger.sign_batch(RECORDS, chain.stranger.nonce())
    with pytest.raises(ChainError, match="not the recorder"):
        chain.stranger.sign_day(20261107, 0, EMPTY_ROOT.hex(), chain.stranger.nonce())
    with pytest.raises(ChainError, match="only reads"):
        chain.reader.nonce()


def test_a_bump_raises_the_fees_and_a_used_nonce_is_reported(chain):
    from eth_account import Account

    nonce = chain.nonce()
    first = chain.sign_batch(RECORDS, nonce)
    bumped = chain.sign_batch(RECORDS, nonce, bump=1)
    assert Account.recover_transaction(first.raw) == chain.address
    assert Account.recover_transaction(bumped.raw) == chain.address

    def fee(signed):
        from eth_account.typed_transactions import TypedTransaction
        from hexbytes import HexBytes

        return TypedTransaction.from_bytes(HexBytes(signed.raw)).as_dict()["maxFeePerGas"]

    assert fee(bumped) > fee(first)
    chain.broadcast(first.raw)
    with pytest.raises(ChainError):
        chain.broadcast(bumped.raw)  # the nonce is spent


@pytest.mark.parametrize("base, tip", [(7, 2), (7, 1), (7, 0), (10**9, 10**6), (30 * 10**9, 10**9)])
def test_each_bump_raises_both_fees_by_a_tenth_at_least(chain, monkeypatch, base, tip):
    """What a node asks of a replacement, down to the few wei that Sepolia's fees are."""
    eth = SimpleNamespace(get_block=lambda _: {"baseFeePerGas": base}, max_priority_fee=tip)
    monkeypatch.setattr(chain, "w3", SimpleNamespace(eth=eth))
    fees = [chain._fees(bump) for bump in range(6)]
    least = max(tip, 1)
    assert fees[0] == {"maxPriorityFeePerGas": least, "maxFeePerGas": 2 * base + least}
    for waiting, replacement in pairwise(fees):
        for name, fee in waiting.items():
            assert replacement[name] > fee and 10 * replacement[name] >= 11 * fee


def test_the_jobs_and_the_outsiders_check_run_on_the_real_client(chain):
    clock, store = Clock(), MemoryStore()
    client, buses, pasted, _ = two_days(chain, clock, store)
    history = client.get(f"/posts/{buses}/history").json()
    assert all(e["chain_status"] == "on_chain" for e in history["entries"])
    findings = check_history(history, chain.reader.score_events(history["post_key"]))
    assert passed(findings), findings
    audits = [client.get(f"/audit/{day}").json() for day in (DAY_1, DAY_2)]
    assert all(a["chain_status"] == "on_chain" for a in audits)
    days = {
        f"{str(e['day'])[:4]}-{str(e['day'])[4:6]}-{str(e['day'])[6:]}": e
        for e in chain.reader.day_events()
    }
    assert passed(check_days(audits, days))

    # The script's four steps, through its own entry point, against the same data.
    import tools.verify_audit as script

    code = script.main(
        [buses, "--day", DAY_2],
        fetch=lambda path: (lambda r: r.json() if r.status_code == 200 else None)(client.get(path)),
        reader=chain.reader,
    )
    assert code == 0
    assert run(client, "batch")["processed"] == 0

    # Each kind of tampering fails its step against the real chain's events too.
    keys = [client.get(f"/posts/{p}/history").json()["post_key"] for p in (buses, pasted)]
    scores = [e for key in keys for e in chain.reader.score_events(key)]
    day_events = by_day(chain.reader.day_events())
    four_steps_pass_and_fail_on_tampering(client, store, buses, pasted, scores, day_events)


def test_every_call_to_the_node_is_an_external_call_of_the_request_line(chain):
    """4.2.5: the chain jobs' request line lists the RPC calls as the dependency `chain`, with the
    failed ones by error class."""
    from backend import metrics

    record, token = metrics.start_request()
    try:
        chain.head()
        chain.balance_wei()
        signed = chain.sign_batch(RECORDS, chain.nonce())
        chain.broadcast(signed.raw)
        with pytest.raises(ChainError):
            chain.receipt("0xnot-a-hash")
    finally:
        metrics.end_request(token)
    (item,) = record.calls()
    assert item["dependency"] == "chain" and item["n"] == 6
    assert item["errors"] == {"error": 1}


# ---- the reads of the event logs, a span of blocks a query


class CappedNode:
    """A stand-in for a hosted node that caps one eth_getLogs query: a query over more than `cap`
    blocks, or one that names no last block, is refused with the error web3 raises for a JSON-RPC
    error. Every query's parameters are kept, in order, for the test to read."""

    def __init__(self, w3, cap: int):
        self.uncapped = w3.eth.get_logs
        self.cap = cap
        self.queries: list[dict] = []
        w3.eth.get_logs = self.get_logs

    def get_logs(self, params):
        from web3.exceptions import Web3RPCError

        self.queries.append(dict(params))
        first, last = params.get("fromBlock"), params.get("toBlock")
        if not isinstance(first, int) or not isinstance(last, int) or last - first + 1 > self.cap:
            error = {"code": -32602, "message": f"block range is limited to {self.cap} blocks"}
            raise Web3RPCError(
                repr(error), rpc_response={"jsonrpc": "2.0", "id": 1, "error": error}
            )
        return self.uncapped(params)

    def spans(self) -> list[tuple[int, int]]:
        return [(query.get("fromBlock"), query.get("toBlock")) for query in self.queries]


CAP = 2
ROUNDS = 3


def record_in_many_blocks(chain) -> None:
    """ROUNDS rounds of a batch of RECORDS and a day's root. eth-tester mines one block per
    transaction: the fixture mines blocks 1 to 3 (two fundings, then the deployment), these six
    transactions blocks 4 to 9, so the head is 9 and a span of CAP blocks from block 0 is five
    queries."""
    for number in range(ROUNDS):
        chain.broadcast(chain.sign_batch(RECORDS, chain.nonce()).raw)
        day = chain.sign_day(20261107 + number, 2 * (number + 1), EMPTY_ROOT.hex(), chain.nonce())
        chain.broadcast(day.raw)
    assert chain.head() == 9


def reader_of(chain, **options):
    """A keyless client of the fixture's contract, with a first block and a span of its own."""
    from backend.adapters.ethereum import EthereumChain, load_artifact

    return EthereumChain(
        "",
        chain.chain_id,
        chain.contract.address,
        None,
        w3=chain.w3,
        abi=load_artifact()["abi"],
        **options,
    )


def in_one_query(chain, event_name: str, argument_filters=None) -> list[dict]:
    """What a node with no cap returns for one query from block 0 to the latest block."""
    from backend.adapters.ethereum import EthereumChain

    event = getattr(chain.contract.events, event_name)()
    logs = event.get_logs(argument_filters=argument_filters, from_block=0, to_block="latest")
    return [EthereumChain._event(log) for log in logs]


def test_the_three_reads_page_and_return_what_one_query_returns(chain):
    record_in_many_blocks(chain)
    post_key = "ab" * 32
    one_post = in_one_query(chain, "ScoreRecorded", {"postKey": bytes.fromhex(post_key)})
    every_score = in_one_query(chain, "ScoreRecorded")
    every_day = in_one_query(chain, "DayRecorded")
    assert (len(one_post), len(every_score), len(every_day)) == (ROUNDS, 2 * ROUNDS, ROUNDS)

    node = CappedNode(chain.w3, CAP)
    reader = reader_of(chain, log_span=CAP)
    assert reader.score_events(post_key) == one_post
    assert reader.all_score_events() == every_score
    assert reader.day_events() == every_day
    pages = [(0, 1), (2, 3), (4, 5), (6, 7), (8, 9)]
    assert node.spans() == pages * 3


def test_the_queries_follow_each_other_from_the_first_block_to_the_head(chain):
    record_in_many_blocks(chain)
    node = CappedNode(chain.w3, CAP)
    reader_of(chain, first_block=3, log_span=CAP).day_events()
    spans = node.spans()
    assert spans[0][0] == 3
    for (_, last), (first, _) in zip(spans, spans[1:], strict=False):
        assert first == last + 1
    assert spans[-1][1] == chain.head()
    assert all(isinstance(last, int) and last - first + 1 <= CAP for first, last in spans)


def test_a_span_wider_than_the_node_takes_is_a_chain_error_with_no_event(chain):
    record_in_many_blocks(chain)
    CappedNode(chain.w3, CAP)
    reader = reader_of(chain, log_span=CAP + 1)
    for read in (
        lambda: reader.score_events("ab" * 32),
        reader.all_score_events,
        reader.day_events,
    ):
        with pytest.raises(ChainError, match="Web3RPCError"):
            read()


def test_events_before_the_first_block_are_not_read_and_one_beyond_the_head_reads_nothing(chain):
    record_in_many_blocks(chain)
    every_day = in_one_query(chain, "DayRecorded")
    node = CappedNode(chain.w3, CAP)
    later = reader_of(chain, first_block=every_day[1]["block"], log_span=CAP).day_events()
    assert later == every_day[1:]
    node.queries.clear()
    beyond = reader_of(chain, first_block=chain.head() + 1, log_span=CAP)
    assert (beyond.all_score_events(), beyond.day_events()) == ([], [])
    assert node.queries == []


def test_the_head_is_read_once_per_read(chain):
    record_in_many_blocks(chain)
    CappedNode(chain.w3, CAP)
    reader = reader_of(chain, log_span=CAP)
    heads = []
    asked = reader.head
    reader.head = lambda: heads.append(1) or asked()
    reader.score_events("ab" * 32)
    reader.all_score_events()
    reader.day_events()
    assert len(heads) == 3


def test_every_page_of_a_posts_read_narrows_by_its_pseudonym(chain):
    record_in_many_blocks(chain)
    node = CappedNode(chain.w3, CAP)
    events = reader_of(chain, log_span=CAP).score_events("ef" * 32)
    assert [event["postKey"] for event in events] == ["ef" * 32] * ROUNDS
    assert len(node.queries) == 5
    for query in node.queries:
        assert str(query["topics"][1]).lower().removeprefix("0x") == "ef" * 32
