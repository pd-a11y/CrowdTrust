"""The Ethereum client of the chain seam (UC-10, system design 4.1.8): CrowdTrustAudit on Sepolia
through web3.py, with the ABI from docs/chain/CrowdTrustAudit.json.

Every call has a cap (`chain_timeout_s`) and every failure is a ChainError, so the jobs degrade as
table 4.9 says; nothing here is on the waiting path of a check or a vote (NFR-PF-6). Transactions
are EIP-1559; a replacement raises both fees by a quarter per bump, above the tenth a node asks for.
The same client reads the events back for the outsider's check, with no key at all, from the block
the contract was deployed in to the latest one, a fixed span of blocks a query (`pages`): one
read of the range for both events, its queries spaced out, and a query the node refuses for its
rate (HTTP 429) or fails (HTTP 5xx) asked again a bounded number of times (`_read`). The check
also asks, the same way, which contract a transaction went to (`sent_to`).
"""

import email.utils
import json
import logging
import math
import pathlib
import random
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from ..metrics import record_call
from .chain import ChainError, NonceUsed, Receipt, Record, Signed, Underpriced
from .rpc_url import leave_out_of_logs, without_url

ARTIFACT = pathlib.Path(__file__).resolve().parents[2] / "docs" / "chain" / "CrowdTrustAudit.json"
FEE_BUMP = 1.25
GAS_MARGIN = 1.2
GWEI = 10**9
# The blocks one query for event logs covers. Most hosted nodes take this many blocks in one query;
# some free plans take far fewer, and the tools that read the logs take a smaller number (--span).
LOG_SPAN = 2_000
# The reads only (`_read`: the event logs, the head they are read up to, and where a transaction
# went), not the recorder's calls. A query starts READ_INTERVAL_S at
# least after the start of the one before: a node's limit is the whole account's, which the
# service shares. A query the node refuses for its rate (HTTP 429) or fails (HTTP 5xx) is asked
# again, READ_ATTEMPTS queries in all, after pauses drawn between half and one and a half times a
# backoff that starts at READ_BACKOFF_S and doubles up to READ_PAUSE_MAX_S, and never shorter
# than the node's Retry-After. The attempts are many because a node can refuse half of the
# queries or more at random, whatever their pace (docs/chain/README.md, "Checking the record").
# A Retry-After over RETRY_AFTER_MAX_S is not waited for: the read fails at once.
READ_INTERVAL_S = 1.0
READ_ATTEMPTS = 20
READ_BACKOFF_S = 1.0
READ_PAUSE_MAX_S = 15.0
RETRY_AFTER_MAX_S = 60.0

log = logging.getLogger(__name__)


def retry_after_s(value: str | None, now: datetime | None = None) -> float | None:
    """The pause a Retry-After header asks for, in seconds: a number of seconds or an HTTP date
    (RFC 9110, 10.2.3), a past date being no pause. None when there is none or it is neither."""
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):  # a year, an hour or a zone out of range
            return None
        when = when if when.tzinfo else when.replace(tzinfo=UTC)
        seconds = (when - (now or datetime.now(UTC))).total_seconds()
    return max(seconds, 0.0) if math.isfinite(seconds) else None


def refusal(error: BaseException) -> tuple[int, float | None] | None:
    """A query the node refused for its rate (HTTP 429) or failed (HTTP 5xx): the status, and the
    pause its Retry-After asks for. None for any other failure, which asking again does not mend:
    a span wider than the node takes, a node that does not answer, a wrong address."""
    response = getattr(error.__cause__, "response", None)
    status = getattr(response, "status_code", None)
    if not isinstance(status, int) or not (status == 429 or 500 <= status <= 599):
        return None
    return status, retry_after_s(response.headers.get("Retry-After"))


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
        read_interval_s: float = READ_INTERVAL_S,
        read_attempts: int = READ_ATTEMPTS,
        web3_retries: bool = True,
    ):
        """`first_block` and `log_span` serve only the reads of the events: the block the
        contract was deployed in (no event is older) and the blocks of one query.
        `read_interval_s` and `read_attempts` serve those reads and `sent_to`: the least time from
        the start of one query to the next, and the times one query may be asked (`_read`). With
        `web3_retries` False, web3 does not ask a failed request again itself (five times within
        about two seconds, whatever the node's Retry-After): the tools' readers turn it off, since
        their reads ask again as `_read` says. The errors leave out `rpc_url`, which holds the
        provider's key, and so do the HTTP library's own log records (rpc_url.py)."""
        from eth_account import Account
        from web3 import HTTPProvider, Web3

        if first_block < 0 or log_span < 1:
            raise ValueError("the first block is 0 or more and the span of a query 1 or more")
        if not read_interval_s >= 0 or read_attempts < 1:
            raise ValueError("the interval between queries is 0 or more and the attempts 1 or more")
        self.first_block = first_block
        self.log_span = log_span
        self.read_interval_s = read_interval_s
        self.read_attempts = read_attempts
        self.sleep, self.clock = time.sleep, time.monotonic
        self._last_query: float | None = None
        self._events: tuple[list[dict], list[dict]] = ([], [])
        self._rpc_url = rpc_url
        leave_out_of_logs(rpc_url)
        self._read_to: int | None = None  # the last block read so far
        retries = {} if web3_retries else {"exception_retry_configuration": None}
        self.w3 = w3 or Web3(
            HTTPProvider(rpc_url, request_kwargs={"timeout": timeout_s}, **retries)
        )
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
            raise ChainError(self._said(error)) from error
        record_call("chain", started)
        return result

    def _said(self, error: BaseException) -> str:
        """An error's type and text, without the node's URL."""
        return without_url(f"{type(error).__name__}: {error}", self._rpc_url)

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
            raise ChainError(self._said(error)) from error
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
        key = bytes.fromhex(post_key).hex()
        return [event for event in self._read_events()[0] if event["postKey"] == key]

    def all_score_events(self) -> list[dict]:
        """Every ScoreRecorded event of the contract, of every post, in block order: after a
        restore, what the old contract holds is compared with the restored database
        (tools/lost_entries.py, 4.2.5)."""
        return list(self._read_events()[0])

    def day_events(self) -> list[dict]:
        """Every DayRecorded event, in block order."""
        return list(self._read_events()[1])

    def sent_to(self, tx_hash: str) -> str | None:
        """The address the transaction `tx_hash` was sent to, in lowercase hex, or None when the
        node does not know the transaction (or it created a contract, and went to no address).
        The outsider's check reads one contract at a time (4.2.5.4): it asks this for an entry,
        or a day's root, whose event the contract does not hold, to tell one recorded on another
        contract from one that is missing. One query of the reads, spaced and asked again as
        `_read` says."""
        from web3.exceptions import TransactionNotFound

        def get():
            try:
                found = self.w3.eth.get_transaction(tx_hash)
            except TransactionNotFound:
                return None
            to = found.get("to") if found is not None else None
            return str(to).lower() if to else None

        return self._read(lambda: self._guard(get), "eth_getTransactionByHash")

    def _read_events(self) -> tuple[list[dict], list[dict]]:
        """Every ScoreRecorded event, of every post, and every DayRecorded event, each in block
        order, both from the same queries. The client keeps what it has read: a later read asks
        for the head again and reads only the blocks after the last one it read, so a run reads
        each block once, and a client kept while blocks are added still sees their events. A read
        that fails adds nothing, so the next one reads those blocks again."""
        kinds = (self.contract.events.ScoreRecorded(), self.contract.events.DayRecorded())
        by_topic = {kind.topic.lower(): kind for kind in kinds}
        head = self._read(self.head, "eth_blockNumber")
        first = (
            self.first_block if self._read_to is None else max(self.first_block, self._read_to + 1)
        )
        found: dict[str, list[dict]] = {topic: [] for topic in by_topic}
        for log in self._logs(list(by_topic), first, head):
            topic = "0x" + bytes(log["topics"][0]).hex()
            found[topic].append(self._event(by_topic[topic].process_log(log)))
        score, day = found.values()
        self._events = (self._events[0] + score, self._events[1] + day)
        self._read_to = head if self._read_to is None else max(self._read_to, head)
        return self._events

    def _logs(self, topics: list[str], first_block: int, head: int) -> list:
        """The contract's logs of the events whose topics `topics` lists, from `first_block` to
        `head`, in block order, one query per span of `log_span` blocks (`pages`), each query
        spaced and asked again as `_read` says.

        The head is read once, before the queries (`_read_events`), and every query names its
        first and its last block, so the pages do not move while the read goes on and the node's
        own default for the last block plays no part. A node caps the blocks of one query, by a
        number that depends on the provider and the plan. The span stays fixed for the whole
        read: it is not halved on a refusal nor grown on success, and the node's error is not read
        for a hint, because the refusal's code and text differ from node to node, a read that
        changes its own span fails slowly and opaquely, and the person who runs the read knows the
        node's plan and sets the span. A query the node refuses, or does not answer, once `_read`
        has done what it can, is a ChainError, and the read then returns nothing: never a part of
        the events."""
        logs = []
        for first, last in pages(first_block, head, self.log_span):
            logs += self._read(
                lambda first=first, last=last: self._query(topics, first, last), "eth_getLogs"
            )
        return logs

    def _query(self, topics: list[str], first: int, last: int) -> list:
        """One eth_getLogs over the blocks `first` to `last`, both included, for the contract's
        events whose topic is any of `topics`."""
        params = {
            "address": self.contract.address,
            "fromBlock": first,
            "toBlock": last,
            "topics": [topics],
        }
        return self._guard(lambda: self.w3.eth.get_logs(params))

    def _read(self, call: Callable[[], Any], method: str) -> Any:
        """One query of the reads, `call`, the JSON-RPC `method` it sends: a span of the event
        logs (eth_getLogs), the head they are read up to (eth_blockNumber), or the transaction
        whose contract `sent_to` asks for (eth_getTransactionByHash). It starts `read_interval_s`
        at least after the one before. A query the node refuses for its rate or fails
        (`refusal`) is asked again after a pause, as READ_ATTEMPTS's comment says,
        `read_attempts` queries at most. Any other failure, the last refusal, or a Retry-After
        over RETRY_AFTER_MAX_S is the ChainError at once, so a node that keeps refusing still
        fails the read. The refusals of a query that is answered in the end are logged with its
        method, so a run's log tells a node that refuses at random from one that does not answer
        at all, and which of its queries the node refused."""
        refusals, status = 0, None
        while True:
            self._pace()
            try:
                answer = call()
            except ChainError as error:
                refused = refusal(error)
                if refused is None:
                    raise
                status, asked = refused
                refusals += 1
                if refusals >= self.read_attempts:
                    raise ChainError(f"{error} (HTTP {status} on {refusals} attempts)") from error
                if asked is not None and asked > RETRY_AFTER_MAX_S:
                    message = f"{error} (the node asks for a pause of {asked:g} s)"
                    raise ChainError(message) from error
                backoff = min(READ_BACKOFF_S * 2 ** (refusals - 1), READ_PAUSE_MAX_S)
                pause = max(random.uniform(0.5 * backoff, 1.5 * backoff), asked or 0.0)
            else:
                if refusals:
                    log.warning(
                        "refused before it was answered, one %s query: HTTP %d, times: %d",
                        method,
                        status,
                        refusals,
                    )
                return answer
            # Out of the except block: an interrupt during the pause would carry the refusal, whose
            # cause quotes the node's URL whole, into its traceback.
            self.sleep(pause)

    def _pace(self) -> None:
        """Waits until `read_interval_s` has passed since the start of the read's last query."""
        if self._last_query is not None:
            wait = self._last_query + self.read_interval_s - self.clock()
            if wait > 0:
                self.sleep(wait)
        self._last_query = self.clock()

    @staticmethod
    def _event(log) -> dict:
        return {
            "event": log["event"],
            "tx_hash": "0x" + bytes(log["transactionHash"]).hex(),
            "block": int(log["blockNumber"]),
            **{name: _hex(value) for name, value in dict(log["args"]).items()},
        }
