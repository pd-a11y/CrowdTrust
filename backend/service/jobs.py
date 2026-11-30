"""Internal jobs (figure 4.1, service layer): the recheck (UC-09), the chain batch and the chain
daily (UC-10), each run under a lease the length of the scheduler's attempt deadline."""

from collections.abc import Callable
from datetime import timedelta

from ..adapters.store import LeaseLost, StoreUnavailable, Transaction
from ..pipeline.chain_recorder import CHAIN_JOB
from ..pipeline.interfaces import FactCheckResult, ReadPost
from ..times import day_of, iso
from .base import Deps, UseCase
from .daily_report import DailyReports
from .errors import ServiceError
from .leases import Leases
from .posts import Posts
from .scoring import verdict_applies
from .settlement import Settlement, fact_check_snapshot, postponed_snapshot

# UC-09: a recheck run stops after this many failures in a row and leaves the rest to the next run.
RECHECK_FAILURES_IN_A_ROW = 5
# UC-15, table 4.4: the recheck deletes a rate-limit record whose expiry is more than this many
# days past, which the TTL should have removed within a day (NFR-PR-2's limit is 30 days).
EXPIRED_RECORD_DAYS = 31
# The registration each job runs under: the two chain jobs share one (4.2.2), so only
# one transaction is ever signed at a time.
LEASE_OF = {"recheck": "recheck", "chain_batch": CHAIN_JOB, "chain_daily": CHAIN_JOB}


class Jobs(UseCase):
    def __init__(self, deps: Deps, posts: Posts, leases: Leases, reports: DailyReports):
        super().__init__(deps)
        self.posts = posts
        self.leases = leases
        self.reports = reports

    def run(self, job: str, runner: Callable[..., tuple[int, int, dict]], **params) -> dict:
        """One run of a scheduled job (UC-09, UC-10), under a lease the length of the scheduler's
        attempt deadline.

        A second trigger while a run holds the lease gets 409 already_running; the scheduler retries
        later, and the work already done is not repeated because every step is idempotent (4.2.2).
        The runner is given its `run_id`, which each of its transactions checks first (C.7); a run
        whose lease was taken over stops there and answers 200, while the run that took over
        carries on. The chain jobs count what they had done before; a recheck stopped this way
        answers 0 and 0, its posts done so far being committed already.
        """
        lease = LEASE_OF[job]
        run_id, running = self.leases.claim(lease, self.settings.task_lease_s)
        if running is not None:
            raise ServiceError("already_running", f"The previous {job} run has not finished.")
        started = self.now()
        try:
            processed, failed, extra = runner(run_id=run_id, **params)
        except LeaseLost:
            self._lease_lost(job)
            processed, failed, extra = 0, 0, {}
        finally:
            self.leases.release(lease, run_id)
        summary = {
            "job": job,
            "started_at": iso(started),
            "finished_at": iso(self.now()),
            "processed": processed,
            "failed": failed,
            **extra,
        }
        # Table 4.10: the summary is written to the log, once per run, as the route returns it.
        self.metrics.event("run_summary", **summary)
        return summary

    def recheck(self, run_id: str) -> tuple[int, int, dict]:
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
        settlement = Settlement(self.pipeline.crowd, self.metrics)
        processed = failed = in_a_row = 0
        stopped = False
        for record in due:
            if in_a_row >= RECHECK_FAILURES_IN_A_ROW or self.now() >= until:
                stopped = True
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
                # C.7: the run's lease is checked first, before the post is read or written.
                self.leases.holds(tx, LEASE_OF["recheck"], run_id)
                self._recheck_post(tx, post_id, result, settlement)

            self.store.transaction(apply)
            if result.searched:
                processed, in_a_row = processed + 1, 0
            else:
                failed, in_a_row = failed + 1, in_a_row + 1
        left = max(0, len(due) - processed - failed)
        reached_all = not stopped and len(due) < self.settings.recheck_batch
        due_left = 0 if reached_all else self._due_left()
        self._review_rate_limits()
        return processed, failed + left, {"due_left": due_left}

    def _review_rate_limits(self) -> None:
        """UC-15, table 4.4: after its posts, a recheck run deletes the rate-limit records the TTL
        missed, those whose expiry is more than EXPIRED_RECORD_DAYS past, `recheck_batch` of
        them at most, so NFR-PR-2 does not rest on the TTL's timing. The design names the IP
        records; a record counted per account expires the same way and holds an account id in
        its key, so the review deletes every expired record and does not tell them apart. The
        event carries only the count, and the store hands no key out: a deletion here means
        the TTL is not doing its work."""
        before = self.now() - timedelta(days=EXPIRED_RECORD_DAYS)
        deleted = self.store.delete_expired_rate_limits(before, self.settings.recheck_batch)
        if deleted:
            self.metrics.event("expired_rate_limits_deleted", count=deleted)

    def _due_left(self) -> int:
        """Table 4.10's recheck backlog: the posts still due when the run ended, read as one page
        of K + 1, so that "more than K" reads K + 1 (4.1.4: no range query, no count of them)."""
        limit = self.settings.recheck_batch + 1
        return len(self.store.posts_due_for_recheck(day_of(self.now()), limit))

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
            record.fact_check = fact_check_snapshot(
                result, until, self.now(), record.excluded_claims
            )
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

    def chain_batch(self, run_id: str) -> tuple[int, int, dict]:
        """About every 15 minutes, one transaction a run (4.2.3): the transaction in flight is
        settled first; with the slot empty, the oldest day root not recorded yet is sent if there
        is one, otherwise up to `chain_batch_size` closed entries, oldest first, of every cause
        (FR-HS-6), and the run waits up to three minutes for two confirmations.

        `processed` is the entries (or the day) put in the transaction sent this run, `failed` the
        entries left for later runs, `tx_hashes` the hashes broadcast this run, replacements
        included; the wallet at the start and the backlog at the end are table 4.10's.
        """
        recorder, sent = self.recorder, []
        processed = left = 0
        wallet = recorder.wallet()
        try:
            free = recorder.settle(run_id, sent)
            pending = self.store.pending_entries(self.settings.chain_batch_size)
            backlog = left = self.store.count_pending()
            if free:
                unrecorded = self.store.unrecorded_anchors()
                if unrecorded and recorder.send_day(run_id, unrecorded[0], sent):
                    processed = 1
                elif not unrecorded and recorder.send_entries(run_id, pending, sent):
                    processed, left = len(pending), backlog - len(pending)
                if processed:
                    recorder.settle(run_id, sent)
        except LeaseLost:
            self._lease_lost("chain_batch")
        return processed, left, {"tx_hashes": sent, **wallet, **recorder.backlog()}

    def chain_daily(self, run_id: str, day: str | None = None) -> tuple[int, int, dict]:
        """Once a day, at 00:10 Asia/Kuala_Lumpur: every finished day up to `day` (yesterday by
        default, never later) that has no anchor yet is anchored, one day at a time in date
        order, its open vote entries closed first (4.2.2, 4.2.4); then the roots not recorded
        yet are sent oldest first, one transaction at a time, each waited for before the next,
        so the DayRecorded events follow the dates. The vote entries closed here go to the chain
        with the next batch run (4.2.3: the daily job sends one transaction).

        Before the days are anchored, each one's report of suspicious votes is logged (4.1.7,
        C.2): a run that stops between the two reports the day again, so every day is reported
        at least once, and a day already anchored is not reported again (`_report`).

        Safe to repeat: a saved anchor is never computed again, and a root in flight is settled
        before anything else is sent. `processed` is the roots sent this run, `failed` the
        anchored days whose root is still to be sent. Each anchor saved keeps the balance read
        at the start, from which later runs know the week's spending (table 4.10).
        """
        yesterday = day_of(self.now() - timedelta(days=1))
        target = min(day or yesterday, yesterday)
        recorder, sent = self.recorder, []
        wallet = recorder.wallet()
        processed = left = 0
        try:
            self._report(recorder.days_to_anchor(target))
            recorder.anchor_days(run_id, target, wallet["balance_wei"])
            # The roots still to be sent, also when the slot is busy and none can go this run.
            left = len(self.store.unrecorded_anchors())
            free = recorder.settle(run_id, sent)
            while free:
                unrecorded = self.store.unrecorded_anchors()
                left = len(unrecorded)
                if not unrecorded or not recorder.send_day(run_id, unrecorded[0], sent):
                    break
                processed, left = processed + 1, left - 1
                free = recorder.settle(run_id, sent)
        except LeaseLost:
            self._lease_lost("chain_daily")
        # The root of the day the run was given: None for a day that has not ended, or one
        # whose anchor this run could not save.
        anchor = self.store.get_anchor(day or yesterday)
        extra = {"tx_hashes": sent, "merkle_root": anchor.merkle_root if anchor else None}
        return processed, left, {**extra, **wallet, **recorder.backlog()}

    def _report(self, days: list[str]) -> None:
        """The report of suspicious votes for the days about to be anchored (4.1.7, C.2). A store
        that does not answer stops the run, as it would stop the anchoring, and the scheduler's
        retry reports the days again. Any other failure of the report is logged as
        `daily_report_failed` and the days are anchored all the same: the anchors are the audit
        trail, and the report only reads, so tools/void_accounts.py can compute it again for
        any day."""
        try:
            self.reports.log_days(days)
        except StoreUnavailable:
            raise
        except Exception as error:
            self.metrics.event("daily_report_failed", kind=type(error).__name__)

    def _lease_lost(self, job: str) -> None:
        """C.7: another run took the job's lease over, or it ended; this run stops here."""
        self.metrics.event("lease_lost", kind=job)
