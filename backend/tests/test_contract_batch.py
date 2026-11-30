"""The audit contract's own tests of 4.3.4 on the in-process chain (eth-tester) with the committed
bytecode: `recordBatch` with one record and with a hundred emits one ScoreRecorded per record, each
field equal to its input, and the gas of each call, read from its receipt, is printed with the gas
per record and the block's limit (run with -s to see it; docs/chain/README.md keeps the figures);
the hundred are mined in one transaction. The contract keeps no storage, so a record repeated in
one batch emits two events: the
duplicates are kept off the chain, by the service. And a chain run whose wallet is low still sends
the entry waiting, and warns once (table 4.10)."""

import hashlib

import pytest

from backend.adapters.chain import Record

from .test_chain import checked, in_flight, make, run
from .test_chain_runs import ETH, Wallet, logged
from .test_ethereum import chain  # noqa: F401 - the contract deployed on eth-tester

pytest.importorskip("eth_tester")

# The batch the service sends at most (Settings.chain_batch_size, 4.2.3).
BATCH = 100


# The fields of a ScoreRecorded event, as the reader names them (table 4.7).
FIELDS = (
    "postKey",
    "trustIndex",
    "machineScore",
    "realVotes",
    "fakeVotes",
    "cause",
    "at",
    "entryHash",
)


def records(count: int) -> list[Record]:
    """`count` different records, each field within its type in the contract."""
    return [
        Record(
            post_key=f"{n + 1:064x}",
            trust_index=n % 101,
            machine=(7 * n) % 101,
            real_votes=n,
            fake_votes=2 * n,
            cause=1 + n % 4,
            at=1792324800 + n,
            entry_hash=hashlib.sha256(str(n).encode()).hexdigest(),
        )
        for n in range(count)
    ]


def as_event(record: Record) -> dict:
    """The fields of the ScoreRecorded event the record should emit, named as the reader names
    them."""
    return {
        "postKey": record.post_key,
        "trustIndex": record.trust_index,
        "machineScore": record.machine,
        "realVotes": record.real_votes,
        "fakeVotes": record.fake_votes,
        "cause": record.cause,
        "at": record.at,
        "entryHash": record.entry_hash,
    }


def sent(audit, batch: list[Record]) -> dict:
    """One recordBatch through the client `audit`, signed, broadcast and mined; its receipt as
    the node gives it."""
    signed = audit.sign_batch(batch, audit.nonce())
    audit.broadcast(signed.raw)
    assert audit.receipt(signed.tx_hash).ok
    return audit.w3.eth.get_transaction_receipt(signed.tx_hash)


def emitted(audit, receipt) -> list[dict]:
    """The eight fields of the ScoreRecorded events of one transaction, in log order."""
    found = [e for e in audit.reader.all_score_events() if e["tx_hash"] == receipt_hash(receipt)]
    return [{key: e[key] for key in FIELDS} for e in found]


def receipt_hash(receipt) -> str:
    return "0x" + bytes(receipt["transactionHash"]).hex()


def test_a_batch_of_one_and_of_a_hundred_emits_each_record_as_given(chain):  # noqa: F811
    one, hundred = records(1), records(BATCH + 1)[1:]
    gas = {}
    for batch in (one, hundred):
        receipt = sent(chain, batch)
        assert emitted(chain, receipt) == [as_event(record) for record in batch]
        gas[len(batch)] = receipt["gasUsed"]
        block = chain.w3.eth.get_block(receipt["blockNumber"])
        print(
            f"recordBatch of {len(batch)}: {receipt['gasUsed']} gas, "
            f"{receipt['gasUsed'] / len(batch):.0f} a record, block limit {block['gasLimit']}"
        )
    # Past the transaction's fixed 21,000, each further record costs the same.
    per_record = (gas[BATCH] - gas[1]) / (BATCH - 1)
    print(f"each record after the first: {per_record:.0f} gas")
    assert gas[BATCH] > gas[1] and per_record > 0


def test_a_record_repeated_in_one_batch_emits_two_events(chain):  # noqa: F811
    [record] = records(1)
    receipt = sent(chain, [record, record])
    assert emitted(chain, receipt) == [as_event(record), as_event(record)]


def test_a_run_with_a_low_balance_still_sends_the_entry_waiting_and_warns(monkeypatch):
    wallet = Wallet(ETH // 100)  # 0.01 ETH, under the 0.05 of table 4.10
    client = make(wallet)
    post_id = checked(client)
    low = logged(monkeypatch, client, "chain_balance_low")
    summary = run(client, "batch")
    assert (summary["processed"], len(summary["tx_hashes"]), wallet.broadcasts) == (1, 1, 1)
    assert in_flight(client).entries == [{"post_id": post_id, "seq": 1}]
    assert low == [{"reason": "threshold", "balance_wei": str(ETH // 100)}]
