"""Internal jobs (figure 4.1, service layer): the recheck (UC-09), the chain batch and the chain
daily (UC-10), each run under a lease the length of the scheduler's attempt deadline."""

from collections.abc import Callable
from datetime import timedelta

from ..adapters.store import AuthorRecord as StoredAuthor
from ..adapters.store import PostRecord, Transaction, UserRecord
from ..pipeline.budget import StepFailed, StepTimeout
from ..pipeline.interfaces import ReadPost
from ..times import day_of, iso
from .base import Deps, UseCase
from .errors import ServiceError
from .leases import Leases
from .posts import Posts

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
        Trust Index through the rating table (FR-FC-3) and updates the author's and the voters'
        reputation, counting only votes cast before it (FR-CR-4, FR-CR-5).
        """
        started = self.now()
        until = started + timedelta(seconds=self.settings.recheck_max_seconds)
        due = self.store.posts_due_for_recheck(day_of(started), self.settings.recheck_batch)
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
            try:
                found, searched = self.pipeline.lookup(read), True
            except (StepTimeout, StepFailed):
                found, searched = None, False

            def apply(tx: Transaction, post_id=post["post_id"], found=found, searched=searched):
                record = tx.get_post(post_id)
                if record is None:
                    return None
                fc = dict(record.fact_check)
                if searched:
                    fc.update(searched=True, last_searched_at=iso(self.now()), **(found or {}))
                applies = bool(fc.get("applies")) and fc.get("mapped_score") is not None
                if not applies:
                    # No verdict, or no answer: the post is due again tomorrow (table 4.9).
                    fc["next_recheck_at"] = iso(self.now() + timedelta(days=1))
                record.fact_check = fc
                seq = record.history_seq
                last = tx.get_entry(post_id, seq) if seq else None
                self.posts.apply_score(tx, record, "fact_check", last)
                tx.put_post(record)
                return record if applies else None

            verdict_record = self.store.transaction(apply)
            if verdict_record is not None:
                self._reputation_after_verdict(verdict_record)
            if searched:
                processed, in_a_row = processed + 1, 0
            else:
                failed, in_a_row = failed + 1, in_a_row + 1
        left = max(0, len(due) - processed - failed)
        return processed, failed + left, {}

    def _reputation_after_verdict(self, record: PostRecord) -> None:
        """FR-CR-4, FR-CR-5 (F7): the voters who matched the verdict gain, the others lose, counting
        only votes cast before it was published; the author's record takes the verdict too.
        """
        fc = record.fact_check or {}
        verdict = self.pipeline.crowd.verdict(fc.get("mapped_score"))
        if verdict is None:
            return
        published = f"{fc['review_date']}T00:00:00Z" if fc.get("review_date") else iso(self.now())
        votes = [
            (v.uid, v.choice, v.cast_at)
            for v in self.store.votes_of_post(record.post["post_id"])
            if v.uid
        ]
        right, wrong = self.pipeline.crowd.settle(votes, verdict, published)
        for uids, field in ((right, "r"), (wrong, "s")):
            for uid in uids:

                def bump(tx: Transaction, uid=uid, field=field):
                    user = tx.get_user(uid)
                    # A deleted account's tombstone has no reputation to change.
                    if isinstance(user, UserRecord):
                        setattr(user, field, getattr(user, field) + 1)
                        tx.put_user(user)

                self.store.transaction(bump)
        handle = record.post.get("author_handle")
        if handle:

            def author(tx: Transaction):
                current = tx.get_author(handle) or StoredAuthor(handle)
                true_count, false_count = self.pipeline.crowd.author_after(
                    current.true_count, current.false_count, verdict
                )
                current.true_count, current.false_count = true_count, false_count
                current.r, current.s = true_count, false_count
                tx.put_author(current)

            self.store.transaction(author)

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
