"""ChainRecorder (figure 4.4, the chain recorder of figure 4.1): the post's pseudonym, the closing
of history entries, and the jobs' work on Sepolia (UC-10, 4.1.8, 4.2.2).

Figure 4.4's four operations are these methods: `post_key(post_id, k_post)` is the HMAC pseudonym
under the HMAC key of Keys; `entry_hash(entry)` happens in `close`, which computes a closed entry's
hash; `record_batch(hashes)` is `record_batch`, which `send_pending` calls for each batch of closed
entries; `record_day(day, hashes)` is `day_anchor` (the Merkle root of the day's log) followed by
`record_day` (its transaction). Transactions are signed here and sent through the Chain adapter.
"""

import uuid
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta

from ..adapters.chain import Chain, ChainError, NoChain, NonceUsed, Receipt, Record, Underpriced
from ..adapters.keys import Keys
from ..adapters.store import DayAnchor, HistoryEntry, Store, Transaction
from ..metrics import Metrics
from ..settings import Settings
from ..times import iso
from .audit import CAUSES, MerkleLog, audit_fields, entry_hash, leaf_hash, post_key, unix_seconds


class ChainRecorder:
    def __init__(
        self,
        chain: Chain | None,
        store: Store,
        keys: Keys,
        settings: Settings,
        clock: Callable[[], datetime] | None = None,
        metrics: Metrics | None = None,
    ):
        self.chain = chain or NoChain()
        self.store = store
        self.settings = settings
        self.now = clock or (lambda: datetime.now(UTC))
        self.metrics = metrics or Metrics()
        # The key it is given: the composition root decides what an empty one means (main.keys_for).
        self.hmac_key = keys.hmac_key

    # ------------------------------------------------------------------ the audit trail (4.1.8)

    def post_key(self, post_id: str, k_post: str) -> str:
        return post_key(self.hmac_key, post_id, k_post)

    def close(self, entry: HistoryEntry, key: str) -> HistoryEntry:
        """Closes an entry: its hash is computed, it waits for the chain (`pending`, C.1), and from
        then on it never changes but for its chain status (I4)."""
        entry.post_key = key
        entry.entry_hash = entry_hash(audit_fields(asdict(entry), key))
        entry.closed_day = entry.day
        entry.chain_status = "pending"
        return entry

    # ------------------------------------------------------------------ the chain (UC-10, 4.2.2)

    def check_balance(self) -> None:
        """Table 4.10: the recorder's wallet below the threshold is one warning per run."""
        try:
            balance = self.chain.balance_wei()
        except ChainError:
            return
        if balance < self.settings.chain_low_balance_wei:
            self.metrics.event("chain_balance_low", balance_wei=balance)

    def settle(self) -> list[str]:
        """Earlier batches first (4.2.2): a mined one is written back, a signed one that never left
        is broadcast, and one not mined within `chain_stuck_minutes` is replaced by a transaction
        with the same nonce and a higher fee. Returns the hashes of the replacements sent.
        """
        replaced = []
        for batch in self.store.unfinished_chain_batches():
            try:
                receipt = self._mined(batch)
                if receipt is not None:
                    self._write_back(batch, receipt)
                elif batch["status"] == "signed":
                    self._resend(batch)
                elif self._stuck(batch):
                    self._resign(batch, batch["bump"] + 1)
                    self._resend(batch)
                    self.metrics.event("chain_replaced", kind=batch["kind"])
                    replaced.append(batch["tx_hash"])
            except ChainError as error:
                self._failed(error)
                break
        return replaced

    def send_pending(self, causes: tuple[str, ...]) -> tuple[int, int, list[str]]:
        """The closed entries of these causes without a batch, oldest first, in batches; a batch
        that fails ends the run and the rest wait for the next one (table 4.9).
        """
        entries = [e for e in self.store.pending_history(causes) if not e.batch_id]
        entries.sort(key=lambda e: (e.at, e.post_id, e.seq))
        sent, tx_hashes = 0, []
        size = self.settings.chain_batch_size
        for start in range(0, len(entries), size):
            chunk = entries[start : start + size]
            try:
                tx_hashes.append(self.record_batch(chunk))
            except ChainError as error:
                self._failed(error)
                break
            sent += len(chunk)
        return sent, len(entries) - sent, tx_hashes

    def record_batch(self, entries: list[HistoryEntry]) -> str:
        records = [
            {
                "post_key": e.post_key,
                "trust_index": e.after,
                "machine": e.machine,
                "real_votes": e.real_votes,
                "fake_votes": e.fake_votes,
                "cause": CAUSES[e.cause],
                "at": unix_seconds(e.at),
                "entry_hash": e.entry_hash,
            }
            for e in entries
        ]
        keys = [{"post_id": e.post_id, "seq": e.seq} for e in entries]
        batch = self._sign({"kind": "batch", "records": records, "keys": keys})
        self._update_targets(batch, {"batch_id": batch["batch_id"], "tx_hash": batch["tx_hash"]})
        self._resend(batch)
        return batch["tx_hash"]

    def day_anchor(self, day: str) -> DayAnchor:
        """The day's anchor: the previous anchor's log plus the leaves of every day since, each
        day's leaves in (post_key, seq) order, once the open vote entries of those days are closed
        (4.2.4). An anchor already on the chain stands as it is.
        """
        existing = self.store.get_anchor(day)
        if existing is not None and existing.tx_hash:
            return existing
        previous = self.store.latest_anchor_before(day)
        if previous is not None:
            log = MerkleLog.from_hex(previous.entry_count, previous.subtree_hashes)
            first = datetime.fromisoformat(previous.day).date() + timedelta(days=1)
        else:
            log = MerkleLog()
            first = datetime.fromisoformat(self.store.first_history_day() or day).date()
        last = datetime.fromisoformat(day).date()
        days = []
        current = first
        while current <= last:
            label = current.isoformat()
            self._close_votes_of(label)
            leaves = self.store.history_closed_on(label)
            for entry in leaves:
                log.append(leaf_hash(entry.entry_hash))
            if leaves:
                days.append(label)
            current += timedelta(days=1)
        anchor = DayAnchor(
            day=day,
            days=days,
            leaves_before=previous.entry_count if previous else 0,
            entry_count=log.count,
            merkle_root=log.root().hex(),
            subtree_hashes=log.to_hex(),
            computed_at=iso(self.now()),
        )
        self.store.put_anchor(anchor)
        return anchor

    def record_day(self, anchor: DayAnchor) -> str | None:
        """The day's root on the chain (FR-HS-7). A chain that fails is counted and the
        anchor waits for the next run: None."""
        try:
            payload = {
                "kind": "day",
                "anchor_day": anchor.day,
                "day": int(anchor.day.replace("-", "")),
                "count": anchor.entry_count,
                "root": anchor.merkle_root,
            }
            batch = self._sign(payload)
            self._update_targets(
                batch, {"batch_id": batch["batch_id"], "tx_hash": batch["tx_hash"]}
            )
            anchor.batch_id, anchor.tx_hash = batch["batch_id"], batch["tx_hash"]
            self._resend(batch)
            return batch["tx_hash"]
        except ChainError as error:
            self._failed(error)
            return None

    def _close_votes_of(self, day: str) -> int:
        """Closes the open vote entries of `day`, each in its own transaction; a vote still merging
        into one is retried by the store's conflict detection and lands on a new entry.
        """
        closed = 0
        for entry in self.store.history_on_day(day, "votes"):
            if entry.entry_hash is not None:
                continue

            def close(tx: Transaction, post_id=entry.post_id, seq=entry.seq):
                current = tx.get_entry(post_id, seq)
                if current is None or current.entry_hash is not None:
                    return False
                record = tx.get_post(post_id)
                key = current.post_key or self.post_key(record.post["post_id"], record.k_post)
                tx.put_entry(self.close(current, key))
                return True

            closed += int(self.store.transaction(close))
        return closed

    def _sign(
        self,
        payload: dict,
        batch: dict | None = None,
        bump: int = 0,
        fresh_nonce: bool = False,
    ) -> dict:
        """Signs a transaction and saves the batch before anything is broadcast, so that its hash is
        known even if the run stops here and the next run sends the same bytes rather than new ones.
        With `batch`, re-signs that batch with the same nonce and a higher fee (a replacement).
        """
        nonce = batch["nonce"] if batch and not fresh_nonce else self.chain.nonce()
        if payload["kind"] == "batch":
            records = [Record(**r) for r in payload["records"]]
            signed = self.chain.sign_batch(records, nonce, bump)
        else:
            day, count, root = payload["day"], payload["count"], payload["root"]
            signed = self.chain.sign_day(day, count, root, nonce, bump)
        if batch is None:
            batch = {
                "batch_id": f"b_{uuid.uuid4().hex[:12]}",
                "kind": payload["kind"],
                "payload": payload,
                "nonce": nonce,
                "created_at": iso(self.now()),
                "replaced": [],
            }
        else:
            batch["replaced"] = [*batch.get("replaced", []), batch["tx_hash"]]
            batch["nonce"] = nonce
        batch.update(
            {
                "tx_hash": signed.tx_hash,
                "raw": signed.raw,
                "bump": bump,
                "status": "signed",
                "sent_at": None,
            }
        )
        self.store.put_chain_batch(batch)
        return batch

    def _broadcast(self, batch: dict) -> None:
        self.chain.broadcast(batch["raw"])
        batch["status"], batch["sent_at"] = "sent", iso(self.now())
        self.store.put_chain_batch(batch)
        self.metrics.event("chain_sent", kind=batch["kind"])

    def _update_targets(self, batch: dict, changes: dict) -> None:
        """Applies `changes` to the batch's entries, or to its day's anchor, where they still point
        to this batch (or to none yet).
        """
        if batch["kind"] == "batch":
            for key in batch["payload"]["keys"]:
                entry = self.store.get_entry(key["post_id"], key["seq"])
                if entry is not None and entry.batch_id in (None, batch["batch_id"]):
                    self.store.put_entry(replace(entry, **changes))
        else:
            anchor = self.store.get_anchor(batch["payload"]["anchor_day"])
            if anchor is not None and anchor.batch_id in (None, batch["batch_id"]):
                # An anchor has no chain_status: recorded_at says it is on the chain.
                kept = {name: value for name, value in changes.items() if name != "chain_status"}
                self.store.put_anchor(replace(anchor, **kept))

    def _mined(self, batch: dict) -> Receipt | None:
        """The receipt of the batch's transaction, or of a replaced one that was mined after all."""
        for tx_hash in [batch["tx_hash"], *reversed(batch.get("replaced", []))]:
            receipt = self.chain.receipt(tx_hash)
            if receipt is not None:
                if tx_hash != batch["tx_hash"]:
                    batch["tx_hash"] = tx_hash
                    self._update_targets(batch, {"tx_hash": tx_hash})
                return receipt
        return None

    def _resign(self, batch: dict, bump: int, fresh_nonce: bool = False) -> None:
        self._sign(batch["payload"], batch, bump, fresh_nonce)
        self._update_targets(batch, {"tx_hash": batch["tx_hash"]})

    def _resend(self, batch: dict) -> None:
        """Broadcasts a signed batch. A nonce the node has used gets a fresh one, an underpriced
        replacement a higher fee, each once per run; anything else stays signed for the next run.
        """
        try:
            self._broadcast(batch)
        except NonceUsed:
            self._resign(batch, 0, fresh_nonce=True)
            self._broadcast(batch)
        except Underpriced:
            self._resign(batch, batch["bump"] + 1)
            self._broadcast(batch)

    def _stuck(self, batch: dict) -> bool:
        sent = datetime.fromisoformat(batch["sent_at"].replace("Z", "+00:00"))
        return self.now() - sent > timedelta(minutes=self.settings.chain_stuck_minutes)

    def _write_back(self, batch: dict, receipt: Receipt) -> None:
        """A mined batch: its entries (or its day's anchor) are on the chain, with the block's time.
        A reverted one frees them for a new batch.
        """
        if not receipt.ok:
            self._update_targets(batch, {"batch_id": None, "tx_hash": None})
            batch["status"] = "reverted"
            self.store.put_chain_batch(batch)
            self.metrics.event("chain_reverted", kind=batch["kind"])
            return
        recorded = iso(datetime.fromtimestamp(receipt.block_time, UTC))
        self._update_targets(
            batch,
            {"chain_status": "on_chain", "tx_hash": batch["tx_hash"], "recorded_at": recorded},
        )
        batch["status"], batch["mined_at"] = "mined", recorded
        self.store.put_chain_batch(batch)
        self.metrics.event("chain_mined", kind=batch["kind"])

    def _failed(self, error: ChainError) -> None:
        self.metrics.event("external_failure", dependency="chain", kind="error")
