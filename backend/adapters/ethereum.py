"""The Ethereum client of the chain seam (UC-10, system design 4.1.8): CrowdTrustAudit on Sepolia
through web3.py, with the ABI from docs/chain/CrowdTrustAudit.json.

Every call has a cap (`chain_timeout_s`) and every failure is a ChainError, so the jobs degrade as
table 4.9 says; nothing here is on the waiting path of a check or a vote (NFR-PF-6). Transactions
are EIP-1559; a replacement raises both fees by a quarter per bump, above the tenth a node asks for.
The same client reads the events back for the outsider's check, with no key at all, from the block
the contract was deployed in to the latest one, a fixed span of blocks a query (`pages`).
"""

import json
import math
import pathlib
import time
from collections.abc import Callable
from typing import Any

from ..metrics import record_call
from .chain import ChainError, NonceUsed, Receipt, Record, Signed, Underpriced

ARTIFACT = pathlib.Path(__file__).resolve().parents[2] / "docs" / "chain" / "CrowdTrustAudit.json"
FEE_BUMP = 1.25
GAS_MARGIN = 1.2
GWEI = 10**9
# The blocks one query for event logs covers. Most hosted nodes take this many blocks in one query;
# some free plans take far fewer, and the tools that read the logs take a smaller number (--span).
LOG_SPAN = 2_000


def pages(first_block: int, head: int, span: int) -> list[tuple[int, int]]:
    """The spans of blocks from `first_block` to `head`, both included, as (first, last) pairs:
    consecutive, not overlapping, each at most `span` blocks wide, the last one ending at `head`.
    An empty list when `first_block` is beyond `head`."""
    found = []
    start = first_block
    while start <= head:
        end = min(start + span - 1, head)
        found.append((start, end))
        start = end + 1
    return found


def raised(fee: int, bump: int) -> int:
    """`fee` raised by a quarter `bump` times, rounded up each time: Sepolia's fees are a few wei,
    where a quarter cut off raises nothing."""
    for _ in range(bump):
        fee = math.ceil(fee * FEE_BUMP)
    return fee


def load_artifact(path: pathlib.Path | str = ARTIFACT) -> dict:
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def _hex(value: Any) -> Any:
    """Event values as the rest of the system writes them: bytes as plain lowercase hex."""
    return bytes(value).hex() if isinstance(value, bytes | bytearray) else value


class EthereumChain:
    def __init__(
        self,
        rpc_url: str,
        chain_id: int,
        contract_address: str,
        private_key: str | None,
        timeout_s: float = 10.0,
        w3=None,
        abi: list | None = None,
        first_block: int = 0,
        log_span: int = LOG_SPAN,
    ):
        """`first_block` and `log_span` serve only the reads of the events: the block the
        contract was deployed in (no event is older) and the blocks of one query."""
        from eth_account import Account
        from web3 import HTTPProvider, Web3

        if first_block < 0 or log_span < 1:
            raise ValueError("the first block is 0 or more and the span of a query 1 or more")
        self.first_block = first_block
        self.log_span = log_span
        self.w3 = w3 or Web3(HTTPProvider(rpc_url, request_kwargs={"timeout": timeout_s}))
        self.chain_id = chain_id
        self.account = Account.from_key(private_key) if private_key else None
        self.address = self.account.address if self.account else None
        self.contract = self.w3.eth.contract(
            address=Web3.to_checksum_address(contract_address),
            abi=abi or load_artifact()["abi"],
        )

    def _guard(self, fn: Callable[[], Any]) -> Any:
        """One call to the node, under the cap, recorded in the request line as an external call
        of the dependency `chain` (4.2.5); any failure is a ChainError."""
        started = time.monotonic()
        try:
            result = fn()
        except ChainError:
            record_call("chain", started, "error")
            raise
        except Exception as error:  # web3, requests, the node: table 4.9's one answer
            record_call("chain", started, "error")
            raise ChainError(f"{type(error).__name__}: {error}") from error
        record_call("chain", started)
        return result

    def _signer(self):
        if self.account is None:
            raise ChainError("no private key: this client only reads")
        return self.account

    # ---- writing (the recorder)

    def nonce(self) -> int:
        signer = self._signer()
        return self._guard(lambda: self.w3.eth.get_transaction_count(signer.address, "pending"))

    def _fees(self, bump: int) -> dict:
        """The two fees, raised `bump` times; the tip is 1 wei at least, or no bump would raise
        it."""
        base = self.w3.eth.get_block("latest").get("baseFeePerGas", 0)
        try:
            priority = self.w3.eth.max_priority_fee
        except Exception:  # noqa: BLE001 - a node without eth_maxPriorityFeePerGas
            priority = GWEI
        tip = raised(max(priority, 1), bump)
        return {"maxPriorityFeePerGas": tip, "maxFeePerGas": raised(2 * base, bump) + tip}

    def _sign(self, call, nonce: int, bump: int) -> Signed:
        signer = self._signer()

        def build():
            fields = {"from": signer.address, "nonce": nonce, "chainId": self.chain_id}
            tx = call.build_transaction({**fields, **self._fees(bump)})
            tx["gas"] = int(tx["gas"] * GAS_MARGIN)
            signed = signer.sign_transaction(tx)
            return Signed(
                "0x" + bytes(signed.hash).hex(), "0x" + bytes(signed.raw_transaction).hex(), nonce
            )

        return self._guard(build)

    def sign_batch(self, records: list[Record], nonce: int, bump: int = 0) -> Signed:
        rows = [
            (
                bytes.fromhex(r.post_key),
                r.trust_index,
                r.machine,
                r.real_votes,
                r.fake_votes,
                r.cause,
                r.at,
                bytes.fromhex(r.entry_hash),
            )
            for r in records
        ]
        return self._sign(self.contract.functions.recordBatch(rows), nonce, bump)

    def sign_day(self, day: int, count: int, root: str, nonce: int, bump: int = 0) -> Signed:
        call = self.contract.functions.recordDay(day, count, bytes.fromhex(root))
        return self._sign(call, nonce, bump)

    def broadcast(self, raw: str) -> None:
        """Sends the signed bytes. A node that already has them is fine; a nonce it has used is
        NonceUsed; a replacement whose fee is too low is Underpriced; anything else is ChainError.
        """
        started = time.monotonic()
        try:
            self.w3.eth.send_raw_transaction(bytes.fromhex(raw.removeprefix("0x")))
        except Exception as error:
            message = str(error).lower()
            if "already known" in message or "known transaction" in message:
                record_call("chain", started)
                return
            if "underpriced" in message:
                record_call("chain", started, "underpriced")
                raise Underpriced(str(error)) from error
            if "nonce" in message:
                record_call("chain", started, "nonce_used")
                raise NonceUsed(str(error)) from error
            record_call("chain", started, "error")
            raise ChainError(f"{type(error).__name__}: {error}") from error
        record_call("chain", started)

    def receipt(self, tx_hash: str) -> Receipt | None:
        from web3.exceptions import TransactionNotFound

        def get():
            try:
                found = self.w3.eth.get_transaction_receipt(tx_hash)
            except TransactionNotFound:
                return None
            if found is None or found.get("blockNumber") is None:
                return None
            block = self.w3.eth.get_block(found["blockNumber"])
            return Receipt(found["status"] == 1, int(found["blockNumber"]), int(block["timestamp"]))

        return self._guard(get)

    def head(self) -> int:
        """The latest block's number, from which a receipt's confirmations are counted."""
        return self._guard(lambda: int(self.w3.eth.block_number))

    def balance_wei(self) -> int:
        signer = self._signer()
        return self._guard(lambda: self.w3.eth.get_balance(signer.address))

    # ---- reading (anyone)

    def score_events(self, post_key: str) -> list[dict]:
        """The ScoreRecorded events of one post, by its pseudonym, in block order."""
        event = self.contract.events.ScoreRecorded()
        logs = self._logs(event, {"postKey": bytes.fromhex(post_key)})
        return [self._event(log) for log in logs]

    def all_score_events(self) -> list[dict]:
        """Every ScoreRecorded event of the contract, of every post, in block order: after a
        restore, what the old contract holds is compared with the restored database
        (tools/lost_entries.py, 4.2.5)."""
        logs = self._logs(self.contract.events.ScoreRecorded())
        return [self._event(log) for log in logs]

    def day_events(self) -> list[dict]:
        """Every DayRecorded event, in block order."""
        logs = self._logs(self.contract.events.DayRecorded())
        return [self._event(log) for log in logs]

    def _logs(self, event, argument_filters: dict | None = None) -> list:
        """An event's logs from the first block to the head, in block order, one query per span
        of `log_span` blocks (`pages`).

        The head is read once, first, and every query names its first and its last block, so the
        pages do not move while the read goes on and the node's own default for the last block
        plays no part. A node caps the blocks of one query, by a number that depends on the
        provider and the plan. The span stays fixed for the whole read: it is not halved on a
        refusal nor grown on success, and the node's error is not read for a hint, because the
        refusal's code and text differ from node to node, a read that changes its own span fails
        slowly and opaquely, and the person who runs the read knows the node's plan and sets the
        span. A query the node refuses, or does not answer, is a ChainError, and the read then
        returns nothing: never a part of the events."""
        head = self.head()
        logs = []
        for first, last in pages(self.first_block, head, self.log_span):
            logs += self._query(event, argument_filters, first, last)
        return logs

    def _query(self, event, argument_filters: dict | None, first: int, last: int) -> list:
        """One eth_getLogs over the blocks `first` to `last`, both included."""
        return self._guard(
            lambda: event.get_logs(
                argument_filters=argument_filters, from_block=first, to_block=last
            )
        )

    @staticmethod
    def _event(log) -> dict:
        return {
            "event": log["event"],
            "tx_hash": "0x" + bytes(log["transactionHash"]).hex(),
            "block": int(log["blockNumber"]),
            **{name: _hex(value) for name, value in dict(log["args"]).items()},
        }
