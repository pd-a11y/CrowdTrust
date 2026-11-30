"""The Ethereum client against the compiled CrowdTrustAudit on an in-process chain (eth-tester):
the two functions emit what they were given, only the recorder may call them, a transaction is
mined and read back, fees rise on a bump, and the service's jobs and the outsider's check run end
to end on the real client (4.3, the audit's acceptance test on a test chain)."""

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
