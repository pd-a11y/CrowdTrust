"""Check (figure 4.1, service layer): register the check, run the pipeline, store the result,
close (4.2.2). One check runs per post; a check that finished is served from the store."""

import statistics
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timedelta

from ..adapters.store import PostRecord, Transaction, new_post_key
from ..pipeline.interfaces import AuthorRecord, CheckRequest, Unreadable
from ..pipeline.pipeline import ScoreUnavailable
from ..times import iso, stamp
from .base import Deps, UseCase
from .errors import ServiceError
from .identity import Identity
from .leases import CHECK_KEEP_DAYS, Leases
from .post_id import text_post_id, x_post_id
from .posts import Posts
from .scoring import half_up, machine_points


def public(check: dict) -> dict:
    """A check as the API returns it: without the TTL field the store keeps on it (4.1.4)."""
    return {key: value for key, value in check.items() if key != "expires_at"}


class Checks(UseCase):
    def __init__(self, deps: Deps, posts: Posts, leases: Leases):
        super().__init__(deps)
        self.posts = posts
        self.leases = leases
        self._durations: list[float] = []

    def check(self, request: CheckRequest, identity: Identity | None) -> dict:
        if request.url is not None:
            post_id = x_post_id(request.url)
            if post_id is None:
                raise ServiceError("post_unreadable", "Only X links.", reason="unsupported_link")
        else:
            post_id = text_post_id(request.text)

        key = f"check:{post_id}"

        def claim(tx: Transaction):
            # 4.2.2: the post and its registration are read in one transaction, so a check that
            # finished while this request waited is served from the cache, never run again (I3).
            current = tx.get_post(post_id)
            rescore = request.override_gate and current is not None and current.score is None
            if current is not None and not rescore:
                return "done", current, None
            run_id, running = self.leases.lease(
                tx,
                key,
                self.settings.check_lease_s,
                lambda t, new: self._progress(new, post_id, "reading", t),
            )
            return ("running" if running else "new"), current, running or run_id

        state, stored, check_id = self.store.transaction(claim)
        if state == "done":
            fresh = f"chk_{uuid.uuid4().hex[:12]}"
            return self._done(fresh, post_id, stored, identity, from_cache=True)
        if state == "running":
            check = public(self.store.get_check(check_id))
            if check["status"] != "done":
                # Running: poll it (FR-CL-6). Failed: the poll shows the error.
                return check
            # It finished between the two reads: the result, as from the cache.
            fresh = f"chk_{uuid.uuid4().hex[:12]}"
            finished = self.store.get_post(post_id)
            return self._done(fresh, post_id, finished, identity, from_cache=True)

        started = time.monotonic()
        try:
            record = self._run(request, post_id, stored, check_id)
            self._durations = (self._durations + [time.monotonic() - started])[-50:]
            return self._done(check_id, post_id, record, identity, from_cache=False)
        except ServiceError as error:
            self.store.put_check(
                {
                    "check_id": check_id,
                    "post_id": post_id,
                    "status": "failed",
                    "error": error.body(),
                    "expires_at": stamp(self.now() + timedelta(days=CHECK_KEEP_DAYS)),
                }
            )
            raise
        finally:
            self.leases.release(key, check_id)

    def typical_seconds(self) -> float | None:
        return round(statistics.median(self._durations), 1) if len(self._durations) >= 5 else None

    def get_check(self, check_id: str) -> dict:
        check = self.store.get_check(check_id)
        if check is None:
            raise ServiceError("not_found", "No such check.")
        return public(check)

    def _progress(
        self, check_id: str, post_id: str, stage: str, tx: Transaction | None = None
    ) -> None:
        """What a client polling GET /checks/{id} sees while the check runs (FR-CL-6)."""
        (tx or self.store).put_check(
            {
                "check_id": check_id,
                "post_id": post_id,
                "status": "running",
                "progress": {"stage": stage, "typical_seconds": self.typical_seconds()},
                "expires_at": stamp(self.now() + timedelta(days=CHECK_KEEP_DAYS)),
            }
        )

    def _done(self, check_id, post_id, record, identity, from_cache) -> dict:
        check = {
            "check_id": check_id,
            "post_id": post_id,
            "status": "done",
            "from_cache": from_cache,
            "result": self.posts.result(record, identity, self.posts.own_vote(record, identity)),
        }
        self.store.put_check(
            {
                **check,
                "result": self.posts.result(record, None, None),
                "expires_at": stamp(self.now() + timedelta(days=CHECK_KEEP_DAYS)),
            }
        )
        return check

    def _run(
        self, request: CheckRequest, post_id: str, stored: PostRecord | None, check_id: str
    ) -> PostRecord:
        """A new check: the pipeline's steps (table 4.9), then the first score in one
        transaction."""
        now = self.now()
        try:
            read = self.pipeline.read(request)
        except Unreadable as error:
            raise ServiceError(
                "post_unreadable", "The link can't be read.", reason=error.reason
            ) from error
        author = self._author(read.author_handle)
        try:
            outcome = self.pipeline.run(
                read,
                author,
                request.override_gate,
                on_stage=lambda stage: self._progress(check_id, post_id, stage),
            )
        except ScoreUnavailable as error:
            raise self._no_score() from error
        gate, gate_failed = outcome.gate, outcome.gate_failed
        first_checked = stored.post["first_checked_at"] if stored else iso(now)
        post = {
            "post_id": post_id,
            "source": read.source,
            "read_via": read.read_via,
            "url": read.url,
            "author_handle": read.author_handle,
            "posted_at": read.posted_at,
            "first_checked_at": first_checked,
            "text": read.text,
        }
        overridden = gate.status != "pass" and request.override_gate
        record = PostRecord(
            post=post,
            gate={
                "status": gate.status,
                "reason": gate.reason,
                "overridden": overridden or gate_failed,
            },
            k_post=stored.k_post if stored and stored.k_post else new_post_key(),
            history_seq=stored.history_seq if stored else 0,
        )
        if outcome.machine is None:
            # The gate stopped the check.
            self.store.put_post(record)
            return record

        machine = outcome.machine
        try:
            # The machine's reasons in whole points (B.9); reasons that cannot share M − 50 are a
            # failed score, as a score that did not arrive is.
            items = machine_points(half_up(machine.m), machine.items)
        except ValueError as error:
            self.metrics.event("check_failed", step="machine", kind="error")
            raise self._no_score() from error
        record.machine = {
            "m": half_up(machine.m),
            "c": half_up(machine.c),
            "s": None if machine.s is None else half_up(machine.s),
            # The record the service built and passed in, never the module's copy of it.
            "author": None if author is None else asdict(author),
            "website_rating": machine.website_rating,
        }
        record.m_unrounded = float(machine.m)
        record.items = items
        record.text_sha256 = machine.text_sha256

        until = (
            datetime.fromisoformat(first_checked) + timedelta(days=self.settings.recheck_days)
        ).date()
        # Not searched when the lookup failed: the post keeps its blended score and is searched
        # again tomorrow.
        found, searched = outcome.fact_check, outcome.searched
        record.fact_check = {
            "found": False,
            "applies": False,
            "stance": None,
            "claim_text": None,
            "rating_text": None,
            "mapped_score": None,
            "publisher": None,
            "review_url": None,
            "review_date": None,
            "next_recheck_at": iso(now + timedelta(days=1)),
            "recheck_until": until.isoformat(),
            "searched": searched,
            "last_searched_at": iso(now) if searched else None,
            **(found or {}),
        }

        def first(tx: Transaction) -> PostRecord:
            # A check whose lease was taken over may have finished meanwhile: its score stands,
            # and history is append-only, so this one writes nothing (I3, 4.1.4).
            current = tx.get_post(post_id)
            if current is not None and current.score is not None:
                return current
            if current is not None:
                record.k_post, record.history_seq = current.k_post, current.history_seq
            self.posts.apply_score(tx, record, "first_check")
            tx.put_post(record)
            return record

        return self.store.transaction(first)

    def _no_score(self) -> ServiceError:
        """A score cannot be missing (table 4.9): the check fails and the client tries again."""
        return ServiceError(
            "service_unavailable",
            "The model did not answer.",
            retry_after=self.settings.service_retry_after_s,
        )

    def _author(self, handle: str | None) -> AuthorRecord | None:
        """The author's record as the contract has it, for the machine score and the API, from the
        stored record read by key (B.10) outside a transaction: one of the four reads of a new
        post's check (4.1.4).

        None for a post without an author (pasted text, page text). A stored record gives its
        counts and their reputation (crowd.reputation); an author without one gets the prior, the
        same formula on zero counts; a removed author (UC-12) gets reputation None and zero counts,
        so nothing of the record enters the score or the API (NFR-PR-4).
        """
        if not handle:
            return None
        stored = self.store.get_author(handle)
        if stored is not None and stored.removed:
            return AuthorRecord(handle, reputation=None, true_count=0, false_count=0)
        true_count, false_count = (stored.true_count, stored.false_count) if stored else (0, 0)
        return AuthorRecord(
            handle, self.pipeline.crowd.reputation(true_count, false_count), true_count, false_count
        )
