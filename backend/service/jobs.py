"""Internal jobs (figure 4.1, service layer): the recheck (UC-09), the chain batch and the chain
daily (UC-10), each run under a lease the length of the scheduler's attempt deadline."""

from collections.abc import Callable
from datetime import timedelta

from ..adapters.store import Transaction
from ..pipeline.interfaces import FactCheckResult, ReadPost
from ..times import day_of, iso
from .base import Deps, UseCase
from .errors import ServiceError
from .leases import Leases
from .posts import Posts
from .scoring import verdict_applies
from .settlement import Settlement, fact_check_snapshot, postponed_snapshot

# UC-09: a recheck run stops after this many failures in a row and leaves the rest to the next run.
RECHECK_FAILURES_IN_A_ROW = 5


class Jobs(UseCase):
    def __init__(self, deps: Deps, posts: Posts, leases: Leases):
        super().__init__(deps)
        self.posts = posts
        self.leases = leases

    def run(self, job: str, runner: Callable[..., tuple[int, int, dict]], **params) -> dict:
        """One run of a scheduled job (UC-09, UC-10), under a lease the length of the scheduler's
        attempt deadline.

        A second trigger while a run holds the lease gets 409 already_running; the scheduler retries
        later, and the work already done is not repeated because every step is idempotent (4.2.2).
        """
        key = f"job:{job}"
        run_id, running = self.leases.claim(key, self.settings.task_lease_s)
        if running is not None:
            raise ServiceError("already_running", f"The previous {job} run has not finished.")
        started = self.now()
        try:
            processed, failed, extra = runner(**params)
        finally:
            self.leases.release(key, run_id)
        return {
            "job": job,
            "started_at": iso(started),
            "finished_at": iso(self.now()),
            "processed": processed,
            "failed": failed,
            **extra,
        }

    def recheck(self) -> tuple[int, int, dict]:
        """UC-09: posts without a verdict are searched again, oldest due first, `recheck_batch` at
        most per run and for `recheck_max_seconds` at most (4.2.3: K = 200 posts or 10 minutes);
        a post not reached waits for the next run, and the summary counts it as left.

        A lookup that fails changes nothing the last lookup found and leaves the post due the
        next day, like one that found nothing, so the same day's runs do not call a failing API for
        it again (table 4.9); five failures in a row end the run. A verdict that applies sets the
        Trust Index through the rating table (FR-FC-3) and, in the same transaction, settles the
        author's and the voters' reputation, counting only votes cast before its publication day
        (FR-CR-4, FR-CR-5, I7). One transaction per post: a rerun repeats nothing.
        """
        started = self.now()
        until = started + timedelta(seconds=self.settings.recheck_max_seconds)
        due = self.store.posts_due_for_recheck(day_of(started), self.settings.recheck_batch)
        settlement = Settlement(self.pipeline.crowd)
        processed = failed = in_a_row = 0
        for record in due:
            if in_a_row >= RECHECK_FAILURES_IN_A_ROW or self.now() >= until:
                break
            post = record.post
            read = ReadPost(
                post["source"],
                post["read_via"],
                post["url"],
                post["author_handle"],
                post["posted_at"],
                post["text"],
            )
            result = self.pipeline.lookup(read, self.now())

            def apply(tx: Transaction, post_id=post["post_id"], result=result) -> None:
                self._recheck_post(tx, post_id, result, settlement)

            self.store.transaction(apply)
            if result.searched:
                processed, in_a_row = processed + 1, 0
            else:
                failed, in_a_row = failed + 1, in_a_row + 1
        left = max(0, len(due) - processed - failed)
        return processed, failed + left, {}

    def _recheck_post(
        self, tx: Transaction, post_id: str, result: FactCheckResult, settlement: Settlement
    ) -> None:
        """The recheck's transaction for one post (4.2.2): every read before the first write. It
        reads the post, builds the new snapshot, reads the tail history entry and what a verdict's
        settlement needs; then writes the score and the history entry, the settlement, and the
        post. A search replaces what the last one found; a failed one keeps it and moves only the
        next recheck to tomorrow (table 4.9), and settles nothing.

        The list of due posts was read before this transaction, so the post is looked at again
        here: one that holds a verdict by now (another run applied it meanwhile) is left exactly
        as it is. Only posts without a verdict are searched again (UC-09), and a verdict is never
        replaced by a later search."""
        record = tx.get_post(post_id)
        if record is None or verdict_applies(record.fact_check):
            return
        stored = record.fact_check
        if result.searched:
            until = stored["recheck_until"]
            record.fact_check = fact_check_snapshot(result, until, self.now())
        else:
            record.fact_check = postponed_snapshot(stored, self.now())
        seq = record.history_seq
        last = tx.get_entry(post_id, seq) if seq else None
        reads = settlement.read(tx, record)
        self.posts.apply_score(tx, record, "fact_check", last)
        if reads is not None:
            settlement.apply(tx, record, reads)
        tx.put_post(record)

    # ------------------------------------------------------------------ the chain (UC-10, 4.2.2)

    def chain_batch(self) -> tuple[int, int, dict]:
        """About every 15 minutes: earlier batches are settled, then the pending first scores and
        verdicts go to the chain in batches of `chain_batch_size` (FR-HS-6).
        """
        self.recorder.check_balance()
        replaced = self.recorder.settle()
        sent, left, tx_hashes = self.recorder.send_pending(("first_check", "fact_check"))
        return sent, left, {"tx_hashes": replaced + tx_hashes}

    def chain_daily(self, day: str | None = None) -> tuple[int, int, dict]:
        """Once a day, at 00:10 Asia/Kuala_Lumpur, for `day` (yesterday by default): the open vote
        entries up to that day are closed, every closed entry not yet anchored joins the Merkle log
        and the root is recorded (FR-HS-7), and the closed vote entries go to the chain (FR-HS-6).

        Safe to repeat: a day's root is determined by its entries, a batch already sent is not sent
        again, and days the task missed are caught up by the next run.
        """
        target = day or day_of(self.now() - timedelta(days=1))
        self.recorder.check_balance()
        anchor = self.recorder.day_anchor(target)
        replaced = self.recorder.settle()
        sent, left, tx_hashes = self.recorder.send_pending(("votes",))
        if anchor.batch_id is None:
            tx_hash = self.recorder.record_day(anchor)
            if tx_hash is not None:
                tx_hashes.append(tx_hash)
        extra = {"tx_hashes": replaced + tx_hashes, "merkle_root": anchor.merkle_root}
        return sent, left, extra
