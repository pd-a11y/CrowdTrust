"""ChainRecorder (figure 4.4, the chain recorder of figure 4.1): the post's pseudonym, the closing
of history entries, and the jobs' work on Sepolia (UC-10, 4.1.8, 4.2.2, 4.2.3).

Figure 4.4's four operations are these methods: `post_key(post_id, k_post)` is the HMAC pseudonym
under the HMAC key of Keys; `entry_hash(entry)` happens in `close`, which computes a closed entry's
hash; `record_batch(hashes)` is `send_entries`, one recordBatch of closed entries; `record_day(day,
hashes)` is `anchor_days` (each day's Merkle root) followed by `send_day` (its recordDay).

One transaction is in flight at a time, kept in the chain jobs' registration (`InFlight`, table
4.3, C.3), and it is saved before it is broadcast, so that a run that stops anywhere leaves its
hash behind. Every run first `settle`s it: it asks for the receipt, broadcasts the same bytes
again if they never left, replaces a transaction stuck for 30 minutes with the same nonce and a
higher fee, and waits up to three minutes for two confirmations; then the entries, or the day's
anchor, are written back once, and the slot is emptied. Only an empty slot lets a run sign a new
transaction. Every transaction that writes the registration first checks the run's lease (C.7).
"""

import math
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction

from ..adapters.chain import (
    Chain,
    ChainError,
    NoChain,
    NonceUsed,
    Receipt,
    Record,
    Signed,
    Underpriced,
    confirmations,
)
from ..adapters.keys import Keys
from ..adapters.store import (
    DayAnchor,
    HistoryEntry,
    InFlight,
    JobRegistration,
    Store,
    Transaction,
    holds,
)
from ..metrics import Metrics
from ..rounding import fraction_half_up
from ..settings import Settings
from ..times import day_of, iso, stamp
from .audit import CAUSES, MerkleLog, audit_fields, entry_hash, leaf_hash, post_key, unix_seconds

# The registration both chain jobs run under (4.2.2): one lease, so one transaction is
# signed at a time and two runs never use the same nonce.
CHAIN_JOB = "chain"


def next_day(day: str) -> str:
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def days_before(day: str, days: int) -> str:
    return (date.fromisoformat(day) - timedelta(days=days)).isoformat()


# Table 4.10: the spending that gives the wallet's days left is the last seven days'.
SPENDING_DAYS = 7


def ready_at(entry: HistoryEntry) -> datetime:
    """The moment a closed entry began to wait for the chain: the time it was closed. A votes
    entry is closed long after its own time, the last vote's: by the daily run after its day, or
    earlier by a verdict (4.1.8), so only the closing says how long it has waited. An entry stored
    without that time has its own."""
    return datetime.fromisoformat((entry.closed_at or entry.at).replace("Z", "+00:00"))


def day_number(day: str) -> int:
    """The day as recordDay takes it: YYYYMMDD."""
    return int(day.replace("-", ""))


def record_of(entry: HistoryEntry) -> dict:
    """The eight fields of the entry's ScoreRecorded event (table 4.7)."""
    return {
        "post_key": entry.post_key,
        "trust_index": entry.after,
        "machine": entry.machine,
        "real_votes": entry.real_votes,
        "fake_votes": entry.fake_votes,
        "cause": CAUSES[entry.cause],
        "at": unix_seconds(entry.at),
        "entry_hash": entry.entry_hash,
    }


class ChainRecorder:
    def __init__(
        self,
        chain: Chain | None,
        store: Store,
        keys: Keys,
        settings: Settings,
        clock: Callable[[], datetime] | None = None,
        metrics: Metrics | None = None,
        sleep: Callable[[float], None] | None = None,
    ):
        self.chain = chain or NoChain()
        self.store = store
        self.settings = settings
        self.now = clock or (lambda: datetime.now(UTC))
        self.metrics = metrics or Metrics()
        # The pause between two asks for a receipt; the tests hand in one that mines instead.
        self.sleep = sleep or time.sleep
        # The key it is given: the composition root decides what an empty one means (main.keys_for).
        self.hmac_key = keys.hmac_key

    # ------------------------------------------------------------------ the audit trail (4.1.8)

    def post_key(self, post_id: str, k_post: str) -> str:
        """The post's pseudonym under the HMAC key (4.1.8). A recorder given no key (the
        administrator's, main.admin_service) refuses, so no pseudonym is ever computed from a
        missing key."""
        if not self.hmac_key:
            raise ValueError("this recorder has no HMAC key, so it computes no pseudonym")
        return post_key(self.hmac_key, post_id, k_post)

    def close(self, entry: HistoryEntry, key: str) -> HistoryEntry:
        """Closes an entry: its hash is computed, it waits for the chain (`pending`, C.1), and from
        then on it never changes but for its chain status (I4). The time of closing is kept beside
        it, for the age of the oldest pending entry (table 4.10); the hash does not cover it."""
        entry.post_key = key
        entry.entry_hash = entry_hash(audit_fields(asdict(entry), key))
        entry.chain_status = "pending"
        entry.closed_at = iso(self.now())
        return entry

    # ------------------------------------------------------------------ the day anchors (4.2.4)

    def anchor_days(
        self, run_id: str, target: str, balance_wei: str | None = None
    ) -> list[DayAnchor]:
        """One anchor per day, in date order, from the day after the newest anchor up to `target`
        (from the first day of the history when there is none): the decision on missed days, one
        anchor and one DayRecorded per day. Each day's open vote entries are closed first; its
        root is the previous day's log plus its own leaves (figure 4.18). A day with no leaves
        gets the previous day's root and count. A saved anchor is never computed again, since a
        finished day's leaves do not change. Every write first checks the run's lease (C.7), so a
        run that was taken over raises LeaseLost and writes nothing more. Each anchor saved
        keeps `balance_wei`, the balance the run read (table 4.10). Returns the days' anchors.
        """
        previous = self.store.latest_anchor_before(next_day(target))
        if previous is not None:
            log = MerkleLog.from_hex(previous.entry_count, previous.subtree_hashes)
        else:
            log = MerkleLog()
        return [
            self._anchor_day(run_id, day, log, balance_wei)
            for day in self._days_after(previous, target)
        ]

    def days_to_anchor(self, target: str) -> list[str]:
        """The days `anchor_days(…, target)` would anchor now, in date order, writing nothing: the
        daily job reports each of them before it anchors them (4.1.7)."""
        return self._days_after(self.store.latest_anchor_before(next_day(target)), target)

    def _days_after(self, previous: DayAnchor | None, target: str) -> list[str]:
        """The days from the one after `previous` (from the first day of the history when there
        is no anchor) up to `target`."""
        day = next_day(previous.day) if previous is not None else self.store.first_history_day()
        days = []
        while day is not None and day <= target:
            days.append(day)
            day = next_day(day)
        return days

    def _anchor_day(
        self, run_id: str, day: str, log: MerkleLog, balance_wei: str | None = None
    ) -> DayAnchor:
        """Closes the day's vote entries, appends its leaves to `log` in (post_key, seq) order and
        saves the day's anchor, in one transaction that checks the run's lease first and writes
        only when the day has no anchor yet. A saved anchor is never written again, so the
        transaction hash and the block time of its root cannot be lost."""
        self._close_votes_of(run_id, day)
        leaves_before = log.count
        for entry in self.store.history_closed_on(day):
            log.append(leaf_hash(entry.entry_hash))
        anchor = DayAnchor(
            day=day,
            leaves_before=leaves_before,
            entry_count=log.count,
            merkle_root=log.root().hex(),
            subtree_hashes=log.to_hex(),
            balance_wei=balance_wei,
        )

        def save(tx: Transaction) -> DayAnchor:
            self._holds(tx, run_id)
            saved = tx.get_anchor(day)
            if saved is None:
                tx.put_anchor(anchor)
            return saved or anchor

        return self.store.transaction(save)

    def _close_votes_of(self, run_id: str, day: str) -> int:
        """Closes the open vote entries of `day`, each in its own transaction, which checks the
        run's lease first (C.7); a vote still merging into one is retried by the store's conflict
        detection and lands on a new entry.
        """
        closed = 0
        for entry in self.store.history_on_day(day, "votes"):
            if entry.entry_hash is not None:
                continue

            def close(tx: Transaction, post_id=entry.post_id, seq=entry.seq):
                self._holds(tx, run_id)
                current = tx.get_entry(post_id, seq)
                if current is None or current.entry_hash is not None:
                    return False
                # An entry carries its post's pseudonym; the post is read only for one that
                # does not (table 4.8 counts one read and one write per entry closed).
                key = current.post_key
                if key is None:
                    record = tx.get_post(post_id)
                    key = self.post_key(record.post["post_id"], record.k_post)
                tx.put_entry(self.close(current, key))
                return True

            closed += int(self.store.transaction(close))
        return closed

    # ------------------------------------------------------------------ the wallet and the backlog

    def wallet(self) -> dict:
        """Table 4.10, at the start of every chain run: the wallet's balance and the days it
        lasts at the last seven days' spending, as the run's summary carries them, with one
        warning when either is low."""
        balance = self.read_balance()
        days_left = self.days_left(balance)
        self.warn_if_low(balance, days_left)
        return {
            "balance_wei": None if balance is None else str(balance),
            "balance_days_left": days_left,
        }

    def read_balance(self) -> int | None:
        """The recorder's balance in wei, or None, with the failure counted, when the node does
        not answer."""
        try:
            return self.chain.balance_wei()
        except ChainError as error:
            self._failed(error)
            return None

    def days_left(self, balance: int | None) -> float | None:
        """How many days `balance` lasts at the last seven days' spending: the balance kept on
        the anchor seven days before the newest one, less today's, is a week's spending. None when
        either balance is missing, or when nothing was spent (a top-up makes it negative)."""
        if balance is None:
            return None
        newest = self.store.latest_anchor_before(next_day(day_of(self.now())))
        if newest is None:
            return None
        week_before = self.store.get_anchor(days_before(newest.day, SPENDING_DAYS))
        if week_before is None or week_before.balance_wei is None:
            return None
        spent = int(week_before.balance_wei) - balance
        if spent <= 0:
            return None
        # The contract's one place, rounded from the integers (B.9).
        return fraction_half_up(Fraction(balance * SPENDING_DAYS, spent), 1)

    def warn_if_low(self, balance: int | None, days_left: float | None) -> None:
        """One warning per run: below the threshold (0.05 ETH), or else fewer days left than
        `chain_low_balance_days` (14)."""
        if balance is not None and balance < self.settings.chain_low_balance_wei:
            self.metrics.event("chain_balance_low", reason="threshold", balance_wei=str(balance))
        elif days_left is not None and days_left < self.settings.chain_low_balance_days:
            self.metrics.event(
                "chain_balance_low",
                reason="runway",
                balance_wei=str(balance),
                balance_days_left=days_left,
            )

    def backlog(self) -> dict:
        """Table 4.10, at the end of every chain run: the closed entries waiting for the chain,
        and how long the oldest has waited since it was closed (`ready_at`), in seconds (the
        alert is at two hours). The oldest is looked for among the first `chain_batch_size` by
        time, the page a batch run sends."""
        waiting = self.store.pending_entries(self.settings.chain_batch_size)
        now = self.now()
        oldest = max((int((now - ready_at(e)).total_seconds()) for e in waiting), default=0)
        return {"pending": self.store.count_pending(), "oldest_pending_seconds": max(0, oldest)}

    # ------------------------------------------------------------------ the slot

    def in_flight(self) -> InFlight | None:
        """The chain jobs' transaction in flight, or None."""
        registration = self.store.get_job(CHAIN_JOB)
        return registration.flight() if registration is not None else None

    def _holds(self, tx: Transaction, run_id: str) -> JobRegistration:
        return holds(tx, CHAIN_JOB, run_id, stamp(self.now()))

    def _save_new(self, run_id: str, flight: InFlight) -> bool:
        """Saves a newly signed transaction before it is broadcast, in one transaction: the lease,
        the slot still empty and, for a day, its anchor's tx_hash still None (decision on missed
        days: the hash is written into the anchor before broadcasting). False writes nothing."""

        def txn(tx: Transaction) -> bool:
            registration = self._holds(tx, run_id)
            anchor = tx.get_anchor(flight.day) if flight.kind == "day" else None
            if registration.in_flight is not None:
                return False
            if flight.kind == "day" and (anchor is None or anchor.tx_hash is not None):
                return False
            registration.in_flight = asdict(flight)
            tx.put_job(registration)
            if anchor is not None:
                tx.put_anchor(replace(anchor, tx_hash=flight.tx_hash))
            return True

        return self.store.transaction(txn)

    def _save(self, run_id: str, flight: InFlight) -> None:
        """Saves the transaction in flight as it now is (sent, or replaced by a new signature);
        a day's anchor takes the new hash."""

        def txn(tx: Transaction) -> None:
            registration = self._holds(tx, run_id)
            anchor = tx.get_anchor(flight.day) if flight.kind == "day" else None
            registration.in_flight = asdict(flight)
            tx.put_job(registration)
            if anchor is not None and anchor.tx_hash != flight.tx_hash:
                tx.put_anchor(replace(anchor, tx_hash=flight.tx_hash))

        self.store.transaction(txn)

    # ------------------------------------------------------------------ signing a new transaction

    def send_entries(self, run_id: str, entries: list[HistoryEntry], sent: list[str]) -> bool:
        """One recordBatch of these closed entries (4.2.3: one transaction per batch run, at most
        `chain_batch_size`): signed, saved in the slot, then broadcast. The entries themselves
        are written only once it is confirmed (table 4.8). True when it was broadcast; its hash
        is added to `sent`. A chain that fails leaves the entries pending (table 4.9)."""
        if not entries:
            return False
        try:
            records = [record_of(e) for e in entries]
            nonce = self.chain.nonce()
            signed = self.chain.sign_batch([Record(**r) for r in records], nonce, 0)
        except ChainError as error:
            self._failed(error)
            return False
        flight = self._new_flight("entries", nonce, signed)
        flight.entries = [{"post_id": e.post_id, "seq": e.seq} for e in entries]
        flight.records = records
        return self._start(run_id, flight, sent)

    def send_day(self, run_id: str, anchor: DayAnchor, sent: list[str]) -> bool:
        """The recordDay(day, entry_count, merkle_root) of one anchor (FR-HS-7), signed, saved in
        the slot and in the anchor, then broadcast. True when it was broadcast."""
        try:
            nonce = self.chain.nonce()
            signed = self._sign_day(anchor, nonce, 0)
        except ChainError as error:
            self._failed(error)
            return False
        flight = self._new_flight("day", nonce, signed)
        flight.day = anchor.day
        return self._start(run_id, flight, sent)

    def _new_flight(self, kind: str, nonce: int, signed: Signed) -> InFlight:
        return InFlight(
            batch_id=f"b_{uuid.uuid4().hex[:12]}",
            kind=kind,
            nonce=nonce,
            tx_hash=signed.tx_hash,
            raw=signed.raw,
            signed_at=iso(self.now()),
        )

    def _start(self, run_id: str, flight: InFlight, sent: list[str]) -> bool:
        if not self._save_new(run_id, flight):
            return False
        try:
            flight = self._broadcast(run_id, flight, sent)
        except ChainError as error:
            self._failed(error)
            return False
        return flight.status == "sent"

    def _sign_day(self, anchor: DayAnchor, nonce: int, bump: int) -> Signed:
        return self.chain.sign_day(
            day_number(anchor.day), anchor.entry_count, anchor.merkle_root, nonce, bump
        )

    def _sign_again(self, flight: InFlight, nonce: int, bump: int) -> InFlight:
        """The same records under `nonce` with fees raised `bump` times; the old hash joins
        `replaced`, so that its receipt is still asked for (C.3)."""
        if flight.kind == "entries":
            records = [Record(**r) for r in flight.records]
            signed = self.chain.sign_batch(records, nonce, bump)
        else:
            signed = self._sign_day(self.store.get_anchor(flight.day), nonce, bump)
        return replace(
            flight,
            nonce=nonce,
            bump=bump,
            tx_hash=signed.tx_hash,
            raw=signed.raw,
            replaced=[*flight.replaced, flight.tx_hash],
            status="signed",
            signed_at=iso(self.now()),
            sent_at=None,
        )

    # ------------------------------------------------------------------ broadcasting

    def _broadcast(
        self, run_id: str, flight: InFlight, sent: list[str], retry: bool = True
    ) -> InFlight:
        """Broadcasts the signed bytes, then saves `sent`. A nonce the node has used and an
        underpriced replacement are each handled once (4.2.2); anything else is a ChainError
        and the transaction stays `signed` for the next run."""
        try:
            self.chain.broadcast(flight.raw)
        except NonceUsed:
            if not retry:
                raise
            return self._nonce_used(run_id, flight, sent)
        except Underpriced:
            if not retry:
                raise
            flight = self._sign_again(flight, flight.nonce, flight.bump + 1)
            self._save(run_id, flight)
            return self._broadcast(run_id, flight, sent, retry=False)
        sent.append(flight.tx_hash)
        flight = replace(flight, status="sent", sent_at=iso(self.now()))
        self._save(run_id, flight)
        self.metrics.event("chain_sent", kind=flight.kind)
        return flight

    def _nonce_used(self, run_id: str, flight: InFlight, sent: list[str]) -> InFlight:
        """The node says the nonce is used. The receipts of every hash are asked for first: one
        found means the transaction was mined meanwhile, and it is waited for, never sent again
        (4.3: one event per entry). Only when none is found is it signed with a fresh nonce."""
        if self._receipt_of(flight) is not None:
            flight = replace(flight, status="sent", sent_at=flight.sent_at or iso(self.now()))
            self._save(run_id, flight)
            return flight
        flight = self._sign_again(flight, self.chain.nonce(), 0)
        self._save(run_id, flight)
        return self._broadcast(run_id, flight, sent, retry=False)

    def _stuck(self, flight: InFlight) -> bool:
        sent_at = datetime.fromisoformat(flight.sent_at.replace("Z", "+00:00"))
        return self.now() - sent_at > timedelta(minutes=self.settings.chain_stuck_minutes)

    def _push(self, run_id: str, flight: InFlight, sent: list[str]) -> InFlight:
        """A transaction with no receipt: broadcast again if it never left (4.1.8: the same
        bytes), or replaced with the same nonce and a higher fee once it has waited for
        `chain_stuck_minutes` (4.2.2)."""
        if flight.status == "signed":
            return self._broadcast(run_id, flight, sent)
        if not self._stuck(flight):
            return flight
        flight = self._sign_again(flight, flight.nonce, flight.bump + 1)
        self._save(run_id, flight)
        self.metrics.event("chain_replaced", kind=flight.kind)
        return self._broadcast(run_id, flight, sent)

    # ------------------------------------------------------------------ settling (4.1.8, 4.2.2)

    def settle(self, run_id: str, sent: list[str]) -> bool:
        """Settles the transaction in flight; True when the slot is empty afterwards.

        It asks for the receipt of the transaction's hash, then of each hash it replaced, newest
        first. Without one it is pushed (`_push`); a receipt with `chain_confirmations` is written
        back. It asks again every `chain_receipt_poll_s` until `chain_receipt_wait_s` has passed
        (4.2.3: three minutes); a transaction still waiting then ends the run's sending, and the
        next run starts here. Hashes broadcast meanwhile are added to `sent`.
        """
        flight = self.in_flight()
        if flight is None:
            return True
        try:
            for attempt in range(self._polls() + 1):
                if attempt:
                    self.sleep(self.settings.chain_receipt_poll_s)
                found = self._receipt_of(flight)
                if found is None:
                    if attempt == 0:
                        flight = self._push(run_id, flight, sent)
                    continue
                tx_hash, receipt = found
                if confirmations(receipt, self.chain.head()) >= self.settings.chain_confirmations:
                    self._write_back(run_id, flight, tx_hash, receipt)
                    return True
        except ChainError as error:
            self._failed(error)
        return False

    def _polls(self) -> int:
        """How many more times a run asks for the receipt after the first."""
        wait, poll = self.settings.chain_receipt_wait_s, self.settings.chain_receipt_poll_s
        return math.ceil(wait / poll) if wait > 0 and poll > 0 else 0

    def _receipt_of(self, flight: InFlight) -> tuple[str, Receipt] | None:
        """The receipt of the transaction, or of one it replaced that was mined after all."""
        for tx_hash in [flight.tx_hash, *reversed(flight.replaced)]:
            receipt = self.chain.receipt(tx_hash)
            if receipt is not None:
                return tx_hash, receipt
        return None

    def _write_back(self, run_id: str, flight: InFlight, tx_hash: str, receipt: Receipt) -> None:
        """One transaction: the lease; the targets read by key; each entry that is still the
        one that was sent (the same hash) written `on_chain` with the batch, the mined hash and
        the block's time, or the anchor's hash and time; and the registration with the slot
        empty, last. A reverted transaction
        writes no entry, so its entries stay pending for the next batch, and a day's anchor gets
        its tx_hash back to None, so its root is sent again."""
        recorded = iso(datetime.fromtimestamp(receipt.block_time, UTC))

        def txn(tx: Transaction) -> None:
            registration = self._holds(tx, run_id)
            if flight.kind == "entries":
                entries = [tx.get_entry(k["post_id"], k["seq"]) for k in flight.entries]
                for entry, record in zip(entries, flight.records, strict=True):
                    # Only the entry that was sent is written: one that no longer exists (a
                    # removed post) is skipped, and so is one that took its key since (the same
                    # link checked again starts at seq 1, with another hash; C.2).
                    sent = entry is not None and entry.entry_hash == record["entry_hash"]
                    if receipt.ok and sent:
                        tx.put_entry(
                            replace(
                                entry,
                                chain_status="on_chain",
                                batch_id=flight.batch_id,
                                tx_hash=tx_hash,
                                recorded_at=recorded,
                            )
                        )
            else:
                anchor = tx.get_anchor(flight.day)
                if anchor is not None and receipt.ok:
                    tx.put_anchor(replace(anchor, tx_hash=tx_hash, recorded_at=recorded))
                elif anchor is not None:
                    tx.put_anchor(replace(anchor, tx_hash=None))
            registration.in_flight = None
            tx.put_job(registration)

        self.store.transaction(txn)
        outcome = "chain_mined" if receipt.ok else "chain_reverted"
        self.metrics.event(outcome, kind=flight.kind)

    def _failed(self, error: ChainError) -> None:
        self.metrics.event("external_failure", dependency="chain", kind="error")
