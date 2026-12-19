"""The Ethereum client against the compiled CrowdTrustAudit on an in-process chain (eth-tester):
the two functions emit what they were given, only the recorder may call them, a transaction is
mined and read back, fees rise on a bump, and the service's jobs and the outsider's check run end
to end on the real client (4.3, the audit's acceptance test on a test chain)."""

import random
from itertools import pairwise
from types import SimpleNamespace

import pytest

from backend.adapters.chain import ChainError, Record
from backend.adapters.memory_store import MemoryStore
from backend.pipeline.audit import EMPTY_ROOT
from backend.pipeline.verify import check_history, passed

from .test_chain import (
    DAY_1,
    DAY_2,
    Clock,
    by_day,
    four_steps_pass_and_fail_on_tampering,
    run,
    step_four,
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


def test_the_node_says_which_address_a_transaction_went_to(chain):
    """4.2.5.4: the outsider's check reads one contract at a time and asks the node where a
    transaction whose event the contract does not hold went: the contract's address or another,
    in lowercase hex, or None for a transaction the node does not know."""
    from eth_account import Account

    signed = chain.sign_batch(RECORDS, chain.nonce())
    chain.broadcast(signed.raw)
    assert chain.reader.sent_to(signed.tx_hash) == chain.contract.address.lower()
    stranger = Account.from_key(STRANGER_KEY).address
    paid = chain.w3.eth.send_transaction(
        {"from": chain.w3.eth.accounts[0], "to": stranger, "value": 1}
    )
    assert chain.reader.sent_to("0x" + bytes(paid).hex()) == stranger.lower()
    assert chain.reader.sent_to("0x" + "00" * 32) is None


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
    assert passed(step_four(audits, by_day(chain.reader.day_events())))

    # The script's four steps, through its own entry point, against the same data, for each day.
    import tools.verify_audit as script

    for day in (DAY_1, DAY_2):
        code = script.main(
            [buses, "--day", day, "--contract", chain.contract.address],
            fetch=lambda path: (lambda r: r.json() if r.status_code == 200 else None)(
                client.get(path)
            ),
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
    """A keyless client of the fixture's contract, with a first block and a span of its own, its
    queries not spaced out unless the test says so."""
    from backend.adapters.ethereum import EthereumChain, load_artifact

    options.setdefault("read_interval_s", 0)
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


def topics_of_both_events(chain) -> list[list[str]]:
    """The topics of a query for both events: either event's signature in the first place."""
    events = chain.contract.events
    return [[events.ScoreRecorded().topic.lower(), events.DayRecorded().topic.lower()]]


def test_the_three_reads_share_one_paged_read_and_return_what_one_query_returns(chain):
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
    assert node.spans() == [(0, 1), (2, 3), (4, 5), (6, 7), (8, 9)]
    for query in node.queries:
        assert [[str(topic).lower() for topic in query["topics"][0]]] == topics_of_both_events(
            chain
        )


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
    node = CappedNode(chain.w3, CAP)
    reader = reader_of(chain, log_span=CAP + 1)
    for read in (
        lambda: reader.score_events("ab" * 32),
        reader.all_score_events,
        reader.day_events,
    ):
        with pytest.raises(ChainError, match="Web3RPCError"):
            read()
    # Each read asked its first span once: asking again does not mend a span the node refuses.
    assert node.spans() == [(0, 2)] * 3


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


def test_the_head_is_read_once_per_read_and_each_block_once_per_client(chain):
    record_in_many_blocks(chain)
    node = CappedNode(chain.w3, CAP)
    reader = reader_of(chain, log_span=CAP)
    heads = []
    asked = reader.head
    reader.head = lambda: heads.append(1) or asked()
    reader.score_events("ab" * 32)
    reader.all_score_events()
    reader.day_events()
    assert len(heads) == 3 and len(node.queries) == 5


def test_a_later_read_reads_only_the_blocks_added_since_and_sees_their_events(chain):
    record_in_many_blocks(chain)
    node = CappedNode(chain.w3, CAP)
    reader = reader_of(chain, log_span=CAP)
    assert len(reader.all_score_events()) == 2 * ROUNDS
    chain.broadcast(chain.sign_batch(RECORDS, chain.nonce()).raw)
    every_score = reader.all_score_events()
    assert len(every_score) == 2 * ROUNDS + len(RECORDS)
    assert every_score[-1]["block"] == chain.head() == 10
    assert node.spans() == [(0, 1), (2, 3), (4, 5), (6, 7), (8, 9), (10, 10)]


def test_a_posts_events_are_picked_by_its_pseudonym_from_the_one_read(chain):
    record_in_many_blocks(chain)
    every_day = in_one_query(chain, "DayRecorded")
    node = CappedNode(chain.w3, CAP)
    reader = reader_of(chain, log_span=CAP)
    events = reader.score_events("EF" * 32)
    assert [event["postKey"] for event in events] == ["ef" * 32] * ROUNDS
    assert reader.day_events() == every_day
    assert len(node.queries) == 5


# ---- a node that limits the rate of its queries


def refused_with(status: int, retry_after: str | None = None):
    """The error the HTTP layer under web3 raises for an answer with HTTP `status`."""
    import requests

    response = requests.Response()
    response.status_code = status
    if retry_after is not None:
        response.headers["Retry-After"] = retry_after
    return requests.HTTPError(f"{status} Error for the test", response=response)


class RefusingNode(CappedNode):
    """A capped node that raises `error()` for each query whose number, from 1, `refuses` names,
    and answers the others as CappedNode does."""

    def __init__(self, w3, refuses, error):
        super().__init__(w3, CAP)
        self.refuses, self.error = refuses, error

    def get_logs(self, params):
        if self.refuses(len(self.queries) + 1):
            self.queries.append(dict(params))
            raise self.error()
        return super().get_logs(params)


class Waits:
    """The reader's clock and sleep: time moves only by the reader's pauses, each kept."""

    def __init__(self, reader):
        self.now, self.pauses = 0.0, []
        reader.clock, reader.sleep = self.clock, self.sleep

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds


def test_a_query_refused_for_the_nodes_rate_is_asked_again_and_the_read_completes(chain, caplog):
    record_in_many_blocks(chain)
    every_score = in_one_query(chain, "ScoreRecorded")
    every_day = in_one_query(chain, "DayRecorded")
    node = RefusingNode(chain.w3, lambda n: n in (1, 2, 4), lambda: refused_with(429, "3"))
    reader = reader_of(chain, log_span=CAP)
    waits = Waits(reader)
    heads, asked = [], reader.head

    def head():
        heads.append(1)
        if len(heads) == 1:
            raise ChainError("HTTPError: 503") from refused_with(503)
        return asked()

    reader.head = head
    assert (reader.all_score_events(), reader.day_events()) == (every_score, every_day)
    assert len(heads) == 3
    assert node.spans() == [(0, 1)] * 3 + [(2, 3)] * 2 + [(4, 5), (6, 7), (8, 9)]
    # The head's 503 has no Retry-After: the first backoff, a second either way by half. The
    # node's Retry-After of 3 s is longer than the first two backoffs drawn, so it is the pause.
    assert 0.5 <= waits.pauses[0] <= 1.5 and waits.pauses[1:] == [3.0, 3.0, 3.0]
    # The run's log says how often the node refused each query it answered in the end, and which.
    said = [record.getMessage() for record in caplog.records if "refused" in record.msg]
    assert said == [
        f"refused before it was answered, one {method} query: HTTP {status}, times: {times}"
        for method, status, times in (
            ("eth_blockNumber", 503, 1),
            ("eth_getLogs", 429, 2),
            ("eth_getLogs", 429, 1),
        )
    ]


def test_a_node_that_refuses_three_queries_in_five_at_random_is_read_to_the_end(chain):
    """No pace gets such a node to answer more: only the number of attempts does."""
    record_in_many_blocks(chain)
    every_score = in_one_query(chain, "ScoreRecorded")
    node = RefusingNode(chain.w3, lambda n: False, lambda: refused_with(429))
    for seed in range(20):
        draw = random.Random(seed)
        node.refuses = lambda n, draw=draw: draw.random() < 0.6
        reader = reader_of(chain, log_span=CAP)
        Waits(reader)
        assert reader.all_score_events() == every_score, seed


@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_node_that_keeps_refusing_fails_the_read_after_the_last_attempt(chain, status):
    from backend.adapters.ethereum import READ_ATTEMPTS, READ_BACKOFF_S, READ_PAUSE_MAX_S

    record_in_many_blocks(chain)
    every_day = in_one_query(chain, "DayRecorded")
    node = RefusingNode(chain.w3, lambda n: True, lambda: refused_with(status))
    reader = reader_of(chain, log_span=CAP)
    waits = Waits(reader)
    with pytest.raises(ChainError, match=f"HTTP {status} on {READ_ATTEMPTS} attempts"):
        reader.day_events()
    assert node.spans() == [(0, 1)] * READ_ATTEMPTS
    backoffs = [min(READ_BACKOFF_S * 2**n, READ_PAUSE_MAX_S) for n in range(READ_ATTEMPTS - 1)]
    assert len(waits.pauses) == len(backoffs)
    for pause, backoff in zip(waits.pauses, backoffs, strict=True):
        assert 0.5 * backoff <= pause <= 1.5 * backoff
    # The failed read kept nothing: once the node answers, the next read reads every block.
    node.refuses = lambda n: False
    assert reader.day_events() == every_day


class RefusingLookups:
    """The node's eth_getTransactionByHash: refused with `error()` for each lookup whose number,
    from 1, `refuses` names, answered by the in-process chain otherwise. Every hash asked is
    kept, in order."""

    def __init__(self, w3, refuses, error):
        self.answer = w3.eth.get_transaction
        self.refuses, self.error = refuses, error
        self.asked: list = []
        w3.eth.get_transaction = self.get_transaction

    def get_transaction(self, tx_hash):
        self.asked.append(tx_hash)
        if self.refuses(len(self.asked)):
            raise self.error()
        return self.answer(tx_hash)


def test_where_a_transaction_went_is_asked_again_and_spaced_as_the_other_reads(chain, caplog):
    """4.2.5.4: the outsider's check asks the node where a transaction went through the reads'
    own path: a lookup refused for the node's rate is asked again after its Retry-After, its
    refusal is logged, and a lookup starts the interval after the one before at least."""
    signed = chain.sign_batch(RECORDS, chain.nonce())
    chain.broadcast(signed.raw)
    node = RefusingLookups(chain.w3, lambda n: n == 1, lambda: refused_with(429, "3"))
    reader = reader_of(chain, read_interval_s=0.25)
    waits = Waits(reader)
    assert reader.sent_to(signed.tx_hash) == chain.contract.address.lower()
    assert reader.sent_to(signed.tx_hash) == chain.contract.address.lower()
    assert node.asked == [signed.tx_hash] * 3
    # The Retry-After of 3 s, longer than the first backoff drawn, then the interval: no time
    # passes but the pauses, so the second lookup waits the whole interval after the first.
    assert waits.pauses == pytest.approx([3.0, 0.25])
    said = [record.getMessage() for record in caplog.records if "refused" in record.msg]
    assert said == [
        "refused before it was answered, one eth_getTransactionByHash query: HTTP 429, times: 1"
    ]


@pytest.mark.parametrize("status", [429, 503])
def test_a_node_that_keeps_refusing_to_say_where_a_transaction_went_fails_the_read(chain, status):
    from backend.adapters.ethereum import READ_ATTEMPTS

    node = RefusingLookups(chain.w3, lambda n: True, lambda: refused_with(status))
    reader = reader_of(chain)
    waits = Waits(reader)
    with pytest.raises(ChainError, match=f"HTTP {status} on {READ_ATTEMPTS} attempts"):
        reader.sent_to("0x" + "00" * 32)
    assert len(node.asked) == READ_ATTEMPTS and len(waits.pauses) == READ_ATTEMPTS - 1


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (lambda: refused_with(400), "400 Error"),
        (lambda: refused_with(429, "3600"), "asks for a pause of 3600 s"),
        (lambda: ConnectionError("no answer"), "no answer"),
    ],
)
def test_a_failure_asking_again_cannot_mend_fails_the_read_at_once(chain, error, said):
    record_in_many_blocks(chain)
    node = RefusingNode(chain.w3, lambda n: True, error)
    reader = reader_of(chain, log_span=CAP)
    waits = Waits(reader)
    with pytest.raises(ChainError, match=said):
        reader.all_score_events()
    assert (len(node.queries), waits.pauses) == (1, [])


def test_the_queries_of_a_read_start_the_interval_apart_at_least(chain):
    record_in_many_blocks(chain)
    node = CappedNode(chain.w3, CAP)
    reader = reader_of(chain, log_span=CAP, read_interval_s=0.25)
    waits = Waits(reader)
    answer = node.get_logs

    def slow(params):
        waits.now += 0.1
        return answer(params)

    chain.w3.eth.get_logs = slow
    reader.all_score_events()
    reader.day_events()
    # The head, then five spans, each query 0.1 s long: the first span waits the whole interval
    # after the head, which took no time, and each later query what is left of it, the second
    # read's head too (no block was added, so it reads no span).
    assert waits.pauses == pytest.approx([0.25, 0.15, 0.15, 0.15, 0.15, 0.15])


def test_the_reads_space_queries_by_default_and_the_tools_turn_off_web3s_own_retry():
    from backend.adapters.ethereum import READ_INTERVAL_S, EthereumChain

    address = "0x" + "12" * 20
    default = EthereumChain("http://127.0.0.1:9", 11155111, address, None)
    tools = EthereumChain("http://127.0.0.1:9", 11155111, address, None, web3_retries=False)
    assert default.read_interval_s == READ_INTERVAL_S == 1.0
    assert default.w3.provider.exception_retry_configuration is not None
    assert tools.w3.provider.exception_retry_configuration is None


def test_a_refused_querys_pause_is_taken_with_no_error_being_handled(chain):
    """An interrupt during the pause then carries no refusal into its traceback: the refusal's
    cause, the HTTP library's error, quotes the node's URL whole."""
    import sys

    node = RefusingNode(chain.w3, lambda n: n == 1, lambda: refused_with(429))
    reader = reader_of(chain, log_span=CAP)
    handling = []
    reader.clock = lambda: 0.0
    reader.sleep = lambda seconds: handling.append(sys.exc_info()[1])
    reader.day_events()
    assert node.spans()[:2] == [(0, 1), (0, 1)]
    assert handling == [None]


# ---- the node's URL, which holds the provider's key, in the client's errors

PROVIDERS_URL = (
    "https://user:not-a-real-password@notarealhostkey.rpc.invalid/v2/not-a-real-path-key"
    "?apikey=not-a-real-query-key"
)
PROVIDERS_KEYS = (
    "not-a-real-password",
    "notarealhostkey",
    "not-a-real-path-key",
    "not-a-real-query-key",
)


@pytest.fixture
def unresolved(monkeypatch):
    """The node's name does not resolve: the HTTP library's error quotes its host, its path and
    its query."""
    import socket

    def fail(*args, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", fail)


def check_without_the_url(error: ChainError) -> None:
    said = str(error)
    assert said.startswith("ConnectionError: ") and "<CHAIN_RPC_URL>" in said, said
    assert [key for key in PROVIDERS_KEYS if key in said] == []
    # The cause is the library's error as it was, for refusal() to read.
    assert any(key in str(error.__cause__) for key in PROVIDERS_KEYS)


def test_a_read_from_a_node_that_cannot_be_reached_fails_without_its_url(unresolved):
    from backend.adapters.ethereum import EthereumChain

    address = "0x" + "12" * 20
    reader = EthereumChain(PROVIDERS_URL, 11155111, address, None, web3_retries=False)
    with pytest.raises(ChainError) as failed:
        reader.head()
    check_without_the_url(failed.value)


def test_a_transaction_sent_to_a_node_that_cannot_be_reached_fails_without_its_url(unresolved):
    from backend.adapters.ethereum import EthereumChain

    address = "0x" + "12" * 20
    writer = EthereumChain(PROVIDERS_URL, 11155111, address, RECORDER_KEY, web3_retries=False)
    with pytest.raises(ChainError) as failed:
        writer.broadcast("0x00")
    check_without_the_url(failed.value)


@pytest.mark.parametrize(
    "after",
    [
        "",
        # The error the record carries quotes the header lines from the one that does not parse,
        # and a node can name the URL, or move its key elsewhere, in one of them.
        f"Content-Location: {PROVIDERS_URL}\r\n",
        "Location: https://moved.invalid/v3/not-a-real-path-key?apikey=not-a-real-query-key\r\n",
    ],
)
def test_the_http_librarys_own_warning_leaves_out_the_url_as_well(monkeypatch, caplog, after):
    """urllib3 logs, at WARNING, the URL it asked when an answer's headers do not parse, with the
    error, and the services write the record and its error to their log as they are
    (backend/logs.py). Here the node answers a read with a header line that has no colon, through
    a socket in memory."""
    import io
    import json
    import logging
    import socket

    import urllib3.connection

    from backend.adapters.ethereum import EthereumChain
    from backend.logs import JsonLines

    class Answering:
        """A connection's socket: it answers the JSON-RPC request it was sent."""

        def __init__(self):
            self.sent = b""

        def sendall(self, data):
            self.sent += bytes(data)

        def makefile(self, *args, **kwargs):
            request = json.loads(self.sent.split(b"\r\n\r\n", 1)[1])
            body = json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": "0x10"}).encode()
            head = (
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n"
                f"X-Broken header line without colon\r\n{after}\r\n"
            )
            return io.BytesIO(head.encode("latin-1") + body)

        def settimeout(self, timeout):
            pass

        def gettimeout(self):
            return None

        def setsockopt(self, *args):
            pass

        def shutdown(self, how):
            pass

        def close(self):
            pass

    def connect(self):
        self.sock = Answering()
        self.is_verified = True

    def unreachable(*args, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", unreachable)
    monkeypatch.setattr(socket, "create_connection", unreachable)
    for connection in (urllib3.connection.HTTPConnection, urllib3.connection.HTTPSConnection):
        monkeypatch.setattr(connection, "connect", connect)
    reader = EthereumChain(PROVIDERS_URL, 11155111, "0x" + "12" * 20, None, web3_retries=False)
    with caplog.at_level(logging.WARNING):
        assert reader.head() == 16
    records = [record for record in caplog.records if record.name.startswith("urllib3")]
    warned = [record.getMessage() for record in records]
    assert len(warned) == 1 and warned[0].startswith("Failed to parse headers (url="), warned
    assert "<CHAIN_RPC_URL>" in warned[0]
    # The error's text stays, without the URL, in the message.
    assert "HeaderParsingError" in warned[0] and "X-Broken header line" in warned[0]
    logged = json.dumps(JsonLines().payload(records[0]))
    assert [key for key in PROVIDERS_KEYS if key in caplog.text or key in logged] == []


def test_the_connection_pools_own_warning_leaves_out_the_url_too(caplog):
    """urllib3's pool logs, at WARNING, a retry after a broken connection with the path and query
    it asked, on a logger of its own, which the filter is on as well."""
    import logging

    from backend.adapters.ethereum import EthereumChain

    EthereumChain(PROVIDERS_URL, 11155111, "0x" + "12" * 20, None, web3_retries=False)
    with caplog.at_level(logging.WARNING):
        logging.getLogger("urllib3.connectionpool").warning(
            "Retrying (%r) after connection broken by '%r': %s",
            "Retry(total=0, connect=None, read=False, redirect=None, status=None)",
            "ProtocolError('Connection aborted.')",
            "/v2/not-a-real-path-key?apikey=not-a-real-query-key",
        )
    assert "<CHAIN_RPC_URL>" in caplog.text
    assert [key for key in PROVIDERS_KEYS if key in caplog.text] == []


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("3", 3.0),
        ("0.5", 0.5),
        ("-2", 0.0),
        (None, None),
        ("", None),
        ("soon", None),
        ("inf", None),
        ("Sat, 12 Dec 2026 02:00:30 GMT", 30.0),
        ("Sat, 12 Dec 2026 01:59:00 GMT", 0.0),
        # Out of range: a year, an hour, a zone too long for the parser's integers, a year past
        # 9999.
        ("Sat, 12 Dec 99999999999 02:00:30 GMT", None),
        ("Sat, 12 Dec 2026 9999999999:00:30 GMT", None),
        ("Sat, 12 Dec 2026 02:00:30 +9999999999999", None),
        ("Sat, 12 Dec 10000 02:00:30 GMT", None),
    ],
)
def test_a_retry_after_is_seconds_or_an_http_date(value, seconds):
    from datetime import UTC, datetime

    from backend.adapters.ethereum import retry_after_s

    assert retry_after_s(value, now=datetime(2026, 12, 12, 2, 0, tzinfo=UTC)) == seconds
