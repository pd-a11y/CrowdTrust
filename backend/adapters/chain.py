"""The chain seam (UC-10, system design 4.1.8): what the scheduled jobs need from Sepolia, a fake
for the tests, and NoChain for a deployment without a wallet.

A transaction is signed first and broadcast second, so that its hash is known and saved before
anything leaves the service: a run that stops in between can broadcast the same bytes again, and a
transaction that does not get mined in time is replaced by one with the same nonce and a higher fee
(4.2.2). The Ethereum client that talks to a real node comes with the contract. Besides the events,
the outsider's check asks the node where a transaction went (`sent_to`), since it reads one
contract at a time (4.2.5.4); the fake answers that too.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Protocol


@dataclass(frozen=True)
class Record:
    """One ScoreRecorded event: the eight fields of table 4.7, nothing about accounts (NFR-PR-6)."""

    post_key: str
    trust_index: int
    machine: int
    real_votes: int
    fake_votes: int
    cause: int
    at: int
    entry_hash: str


@dataclass(frozen=True)
class Signed:
    tx_hash: str
    raw: str
    nonce: int


@dataclass(frozen=True)
class Receipt:
    ok: bool
    block_number: int
    block_time: int


class ChainError(Exception):
    """Sepolia or the RPC provider did not do it: the entries stay pending for the next run."""


class NonceUsed(ChainError):
    """The node has already used this nonce for this address: the transaction, or another one,
    was mined meanwhile. The batch is signed again with a fresh nonce.
    """


class Underpriced(ChainError):
    """A replacement whose fee is not enough above the waiting transaction's. Bumped again."""


class Chain(Protocol):
    def nonce(self) -> int: ...
    def sign_batch(self, records: list[Record], nonce: int, bump: int = 0) -> Signed: ...
    def sign_day(self, day: int, count: int, root: str, nonce: int, bump: int = 0) -> Signed: ...
    def broadcast(self, raw: str) -> None: ...
    def receipt(self, tx_hash: str) -> Receipt | None: ...
    def head(self) -> int: ...
    def balance_wei(self) -> int: ...


def confirmations(receipt: Receipt, head: int) -> int:
    """How many blocks hold the transaction or follow it: the block that holds it is the first
    (C.3: an entry is on_chain after two)."""
    return head - receipt.block_number + 1


class NoChain:
    """No RPC URL configured: nothing is sent and every entry stays pending, as in the skeleton."""

    def nonce(self) -> int:
        raise ChainError("no chain configured")

    def sign_batch(self, records, nonce, bump=0) -> Signed:
        raise ChainError("no chain configured")

    def sign_day(self, day, count, root, nonce, bump=0) -> Signed:
        raise ChainError("no chain configured")

    def broadcast(self, raw) -> None:
        raise ChainError("no chain configured")

    def receipt(self, tx_hash) -> Receipt | None:
        return None

    def head(self) -> int:
        raise ChainError("no chain configured")

    def balance_wei(self) -> int:
        raise ChainError("no chain configured")


def event_of(record: Record) -> dict:
    """The ScoreRecorded event's fields, named as the contract names them."""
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


class FakeChain:
    """An in-memory chain for the tests.

    Broadcast transactions wait in a mempool until `mine()`, which makes one block, empty when the
    mempool is; a later transaction with the same nonce replaces the earlier one, and a nonce
    already mined is refused (NonceUsed), as on Ethereum. `mode` is ok, error (every call fails),
    offline (only the broadcast fails) or drop (a broadcast is accepted and the transaction
    never mined). The events of mined transactions are kept, decoded, for the verification
    tests. Every transaction goes to one contract, at `address` (lowercase hex).
    """

    def __init__(self, mode: str = "ok", address: str = "0x" + "aa" * 20):
        self.mode = mode
        self.address = address.lower()
        self.mempool: dict[int, tuple[str, dict]] = {}
        self.mined: dict[str, Receipt] = {}
        self.mined_nonces: set[int] = set()
        self.events: list[dict] = []
        self.blocks = 0
        self.broadcasts = 0

    def _fail(self) -> None:
        if self.mode == "error":
            raise ChainError("the RPC provider did not answer")

    def nonce(self) -> int:
        self._fail()
        return max(set(self.mempool) | self.mined_nonces, default=-1) + 1

    def _sign(self, payload: dict, nonce: int, bump: int) -> Signed:
        raw = json.dumps({"nonce": nonce, "bump": bump, **payload}, sort_keys=True)
        return Signed("0x" + hashlib.sha256(raw.encode()).hexdigest(), raw, nonce)

    def sign_batch(self, records: list[Record], nonce: int, bump: int = 0) -> Signed:
        self._fail()
        return self._sign({"kind": "batch", "records": [asdict(r) for r in records]}, nonce, bump)

    def sign_day(self, day: int, count: int, root: str, nonce: int, bump: int = 0) -> Signed:
        self._fail()
        return self._sign({"kind": "day", "day": day, "count": count, "root": root}, nonce, bump)

    def broadcast(self, raw: str) -> None:
        self._fail()
        if self.mode == "offline":
            raise ChainError("the RPC provider did not take the transaction")
        self.broadcasts += 1
        if self.mode == "drop":
            return
        payload = json.loads(raw)
        if payload["nonce"] in self.mined_nonces:
            raise NonceUsed("nonce too low")
        self.mempool[payload["nonce"]] = ("0x" + hashlib.sha256(raw.encode()).hexdigest(), payload)

    def mine(self, at: int) -> None:
        """Puts everything in the mempool into one block mined at `at` (Unix seconds)."""
        self.blocks += 1
        for nonce in sorted(self.mempool):
            tx_hash, payload = self.mempool[nonce]
            if payload["kind"] == "batch":
                for fields in payload["records"]:
                    self.events.append(
                        {"event": "ScoreRecorded", "tx_hash": tx_hash, **event_of(Record(**fields))}
                    )
            else:
                self.events.append(
                    {
                        "event": "DayRecorded",
                        "tx_hash": tx_hash,
                        "day": payload["day"],
                        "entryCount": payload["count"],
                        "merkleRoot": payload["root"],
                    }
                )
            self.mined[tx_hash] = Receipt(True, self.blocks, at)
            self.mined_nonces.add(nonce)
        self.mempool.clear()

    def receipt(self, tx_hash: str) -> Receipt | None:
        self._fail()
        return self.mined.get(tx_hash)

    def sent_to(self, tx_hash: str) -> str | None:
        """The address a transaction went to: the contract's for one this chain mined, None for
        any other, as a node answers for a transaction it does not know."""
        self._fail()
        return self.address if tx_hash in self.mined else None

    def head(self) -> int:
        """The latest block's number: the blocks mined so far."""
        self._fail()
        return self.blocks

    def balance_wei(self) -> int:
        return 10**18
