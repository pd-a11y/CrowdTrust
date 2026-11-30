"""The Ethereum client of the chain seam (UC-10, system design 4.1.8): CrowdTrustAudit on Sepolia
through web3.py, with the ABI from docs/chain/CrowdTrustAudit.json.

Every call has a cap (`chain_timeout_s`) and every failure is a ChainError, so the jobs degrade as
table 4.9 says; nothing here is on the waiting path of a check or a vote (NFR-PF-6). Transactions
are EIP-1559; a replacement raises both fees by a quarter per bump, above the tenth a node asks for.
The same client reads the events back for the outsider's check, with no key at all.
"""

import json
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
    ):
        from eth_account import Account
        from web3 import HTTPProvider, Web3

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
        base = self.w3.eth.get_block("latest").get("baseFeePerGas", 0)
        try:
            priority = self.w3.eth.max_priority_fee
        except Exception:  # noqa: BLE001 - a node without eth_maxPriorityFeePerGas
            priority = GWEI
        factor = FEE_BUMP**bump
        priority = int(priority * factor)
        return {"maxPriorityFeePerGas": priority, "maxFeePerGas": int(2 * base * factor) + priority}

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

    def score_events(self, post_key: str, from_block: int = 0) -> list[dict]:
        """The ScoreRecorded events of one post, by its pseudonym, in block order."""
        event = self.contract.events.ScoreRecorded()
        logs = self._guard(
            lambda: event.get_logs(
                from_block=from_block, argument_filters={"postKey": bytes.fromhex(post_key)}
            )
        )
        return [self._event(log) for log in logs]

    def all_score_events(self, from_block: int = 0) -> list[dict]:
        """Every ScoreRecorded event of the contract, of every post, in block order: after a
        restore, what the old contract holds is compared with the restored database
        (tools/lost_entries.py, 4.2.5)."""
        event = self.contract.events.ScoreRecorded()
        logs = self._guard(lambda: event.get_logs(from_block=from_block))
        return [self._event(log) for log in logs]

    def day_events(self, from_block: int = 0) -> list[dict]:
        """Every DayRecorded event, in block order."""
        event = self.contract.events.DayRecorded()
        logs = self._guard(lambda: event.get_logs(from_block=from_block))
        return [self._event(log) for log in logs]

    @staticmethod
    def _event(log) -> dict:
        return {
            "event": log["event"],
            "tx_hash": "0x" + bytes(log["transactionHash"]).hex(),
            "block": int(log["blockNumber"]),
            **{name: _hex(value) for name, value in dict(log["args"]).items()},
        }
