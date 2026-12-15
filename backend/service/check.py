"""Check (figure 4.1, service layer): the life of one check (4.2.2).

A check is registered on the post: `posts/{id}.running_check_id` names `checks/{check_id}`, which
holds its status and when it started. One transaction reads the post and the check it points to:
a stored result is the answer and nothing is written; a check running within its lease is answered
as running (202); otherwise a new registration takes its place, two writes. The request then runs
the steps and writes nothing until the end, when one closing transaction first makes sure the post
still points to this check, gives up every write if it does not, and otherwise writes the result,
the history entry and the check's end, and clears the pointer. A check that stopped half-way leaves
only its registration, which expires by the clock: nobody writes that it expired. A poller reads
the check document only, and the stage it shows comes from the clock (4.1.3).
"""

import copy
import statistics
import time
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta

from ..adapters.store import CheckRecord, PostRecord, Transaction, new_post_key
from ..metrics import set_post_id
from ..pipeline.budget import Deadline
from ..pipeline.interfaces import AuthorRecord, CheckRequest, ReadPost, Unreadable
from ..pipeline.pipeline import DeadlinePassed, GateUnavailable, ModelBusy, ScoreUnavailable
from ..rounding import half_up, half_up_places
from ..times import iso, stamp
from .base import Deps, UseCase
from .errors import ServiceError
from .identity import Identity
from .post_id import text_post_id, x_post_id
from .posts import Posts, holds_result
from .scoring import machine_points
from .settlement import Settlement, fact_check_snapshot

# A finished or failed check stays readable for this long (table 4.4), then the TTL policy removes
# it.
CHECK_KEEP_DAYS = 7

# Table 4.9, B.2: model failures in a row under one model version after which a post answers
# check_failed. A check the model was too busy for is not one: it neither counts nor resets.
CHECK_FAILURES = 3

# 4.1.3, B.3: the steps a poller sees, in order.
STAGES = ("reading", "checking_claim", "finding_fact_checks", "scoring")


def new_check_id() -> str:
    return f"chk_{uuid.uuid4().hex[:12]}"


def searched(record: PostRecord) -> bool | None:
    """Whether a scored post's fact-check lookup answered; None for a post the gate stopped."""
    if record.machine is None or record.fact_check is None:
        return None
    return record.fact_check.get("searched")


def _instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass
class Registration:
    """What the registration transaction found: a stored result, a running check, or a new
    registration (4.2.2)."""

    state: str  # stored, running or new
    record: PostRecord | None
    check: CheckRecord | None = None
    taken_over: bool = False


class Checks(UseCase):
    def __init__(self, deps: Deps, posts: Posts):
        super().__init__(deps)
        self.posts = posts
        self.settlement = Settlement(deps.pipeline.crowd, deps.metrics)
        self._durations: list[float] = []

    # ------------------------------------------------------------------ POST /checks

    def check(
        self, request: CheckRequest, identity: Identity | None, deadline: Deadline | None = None
    ) -> dict:
        # 4.2.1: the limit T of a public route bounds the whole request. The route takes it once,
        # when it starts; a caller that passes none gets it from here.
        deadline = deadline or Deadline(self.settings.public_timeout_s)
        if request.url is not None:
            post_id = x_post_id(request.url)
            if post_id is None:
                raise ServiceError("post_unreadable", "Only X links.", reason="unsupported_link")
        else:
            post_id = text_post_id(request.text)
        return self._check(post_id, request, identity, deadline)

    def _check(
        self,
        post_id: str,
        request: CheckRequest,
        identity: Identity | None,
        deadline: Deadline,
        given: ReadPost | None = None,
    ) -> dict:
        """One check of `post_id`: registered, run and closed. `given` is a text already in hand
        (the page text of a link X did not answer for), which is not read again."""
        # 4.2.5: the request line names the post the check runs under, from here on, so a check
        # that fails later still names it; a page-text fallback names the text's id instead.
        set_post_id(post_id)
        try:
            # Once T has passed nothing more is registered or run.
            self._in_time(deadline)
            registration = self._register(post_id, request.override_gate)
            if registration.state == "stored":
                # No check document is kept for an answer from the store: its id cannot be polled.
                return self._done(new_check_id(), registration.record, identity, from_cache=True)
            if registration.state == "running":
                return self._running(registration.check)
            if registration.taken_over:
                self.metrics.event("lease_taken_over", kind="check")
            return self._run_and_close(registration, request, identity, deadline, given)
        except DeadlinePassed as error:
            # 4.2.1: the request ends with 503 and a check it registered is not closed; the
            # registration stands until the lease ends, and the next request after that takes it
            # over.
            self._attempt_failed(post_id, "time_limit", "timeout")
            raise self._unavailable("The check ran out of time.") from error

    def _run_and_close(
        self,
        registration: "Registration",
        request: CheckRequest,
        identity: Identity | None,
        deadline: Deadline,
        given: ReadPost | None,
    ) -> dict:
        check = registration.check
        started = time.monotonic()
        try:
            self._in_time(deadline)
            read = given or self._read(request, deadline)
        except ServiceError as error:
            self._close_failed(check, error)
            if error.reason == "unavailable" and request.page_text:
                # Table 4.9, 4.1.3: X did not answer, so the page text is checked as a pasted
                # text would be, under its own id; the link's post was not read and gets no
                # result (B.3).
                text = request.page_text.strip()
                page = ReadPost("text", "page_text", None, None, None, text)
                text_id = text_post_id(request.page_text)
                return self._check(text_id, request, identity, deadline, page)
            if error.reason == "unavailable":
                # Table 4.10: X did not answer and no page text came with the link.
                self.metrics.event("degraded_check", kind="unavailable", post_id=check.post_id)
            raise
        try:
            built = self._run(request, registration.record, read, deadline)
        except GateUnavailable as error:
            # Table 4.9: no result without the gate, and nothing of one is stored.
            self._attempt_failed(check.post_id, "gate", error.kind)
            failure = self._unavailable("The relevance gate did not answer.")
            self._close_failed(check, failure)
            raise failure from error
        except ModelBusy as error:
            # Table 4.9: the load's doing, not the post's; closed like any failure of the service
            # and not counted toward check_failed.
            self._attempt_failed(check.post_id, "machine", error.kind)
            failure = self._unavailable("The model is busy with other checks.")
            self._close_failed(check, failure)
            raise failure from error
        except ScoreUnavailable as error:
            # A score cannot be missing (table 4.9): the check fails and the client tries again.
            self._attempt_failed(check.post_id, "machine", error.kind)
            failure = self._unavailable("The model did not answer.")
            self._close_failed(check, failure, model_failed=True)
            raise failure from error
        self._in_time(deadline)
        closed, current = self._close(check, built)
        if not closed:
            # Taken over after its lease (4.2.2): this request wrote nothing, and answers from what
            # is stored now.
            if holds_result(current):
                return self._done(new_check_id(), current, identity, from_cache=True)
            raise self._unavailable("The check was taken over by another request.")
        self._durations = (self._durations + [time.monotonic() - started])[-50:]
        if searched(current) is False:
            # Table 4.10: the lookup failed; counted once the check is stored.
            self.metrics.event("degraded_check", kind="searched_false", post_id=check.post_id)
        return self._done(check.check_id, current, identity, from_cache=False)

    def _attempt_failed(self, post_id: str, step: str, kind: str) -> None:
        """One attempt of a check failed with 503 (the gate, the model or the limit T): counted,
        but it is not the post's check_failed, which only three model failures reach."""
        self.metrics.event("check_attempt_failed", step=step, kind=kind, post_id=post_id)

    def _done(self, check_id: str, record: PostRecord, identity, from_cache: bool) -> dict:
        """The answer 200 of POST /checks, counted as `check_done` (table 4.10): a check that ran
        is a new check of the day, and every one counts in the share of degraded checks."""
        self.metrics.event(
            "check_done",
            post_id=record.post["post_id"],
            from_cache=from_cache,
            outcome="gated" if record.machine is None else "scored",
            searched=searched(record),
            read_via=record.post.get("read_via"),
        )
        return self._answer(check_id, record, identity, from_cache)

    @staticmethod
    def _in_time(deadline: Deadline) -> None:
        if deadline.passed():
            raise DeadlinePassed()

    def _unavailable(self, message: str) -> ServiceError:
        return ServiceError(
            "service_unavailable", message, retry_after=self.settings.service_retry_after_s
        )

    def _read(self, request: CheckRequest, deadline: Deadline) -> ReadPost:
        """Step 1 (table 4.9). A private or deleted post is a normal result, and the page text is
        dropped with it; X not answering is `unavailable`."""
        try:
            return self.pipeline.read(request, deadline)
        except Unreadable as error:
            raise ServiceError(
                "post_unreadable", "The link can't be read.", reason=error.reason
            ) from error

    def _register(self, post_id: str, override_gate: bool) -> Registration:
        """The registration transaction (4.2.2, C.6): reads the post and the check it points to,
        then writes nothing, or the new check and the pointer on the post."""
        now = self.now()

        def register(tx: Transaction) -> Registration:
            current = tx.get_post(post_id)
            # "Check anyway" on a post the gate stopped scores it again (FR-RG-5).
            rescore = override_gate and holds_result(current) and current.score is None
            if holds_result(current) and not rescore:
                return Registration("stored", current)
            if current is not None and self._failed_out(current):
                # Table 4.9, B.2: three model failures in a row under this model version; nothing
                # is registered or run until the version changes.
                raise ServiceError(
                    "check_failed", "This post cannot be checked under the running model version."
                )
            taken_over = False
            if current is not None and current.running_check_id:
                running = tx.get_check(current.running_check_id)
                if running is not None and running.status == "running":
                    if not self._expired(running, now):
                        return Registration("running", current, running)
                    taken_over = True
            check = CheckRecord(
                check_id=new_check_id(),
                post_id=post_id,
                status="running",
                started_at=stamp(now),
                expires_at=stamp(now + timedelta(days=CHECK_KEEP_DAYS)),
            )
            # 4.1.8.5: a post's pseudonym is made with its document, here and nowhere else,
            # whether or not this check ends with a result; a stored document keeps its own.
            record = current or PostRecord(post={"post_id": post_id}, post_key=new_post_key())
            record.running_check_id = check.check_id
            tx.put_check(check)
            tx.put_post(record)
            return Registration("new", record, check, taken_over)

        return self.store.transaction(register)

    def _close(self, check: CheckRecord, built: PostRecord) -> tuple[bool, PostRecord | None]:
        """The closing transaction of a check that ends with a result (4.2.2): the post, its
        history entry, the check's end and, when a new verdict applies, the author's record (its
        settlement, I7), at most four writes (4.1.4), only while the post still points to this
        check. Returns whether it wrote, and the post as stored now (as written, when it
        wrote)."""

        def close(tx: Transaction) -> tuple[bool, PostRecord | None]:
            current = tx.get_post(check.post_id)
            if current is None or current.running_check_id != check.check_id:
                return False, current
            # A fresh copy each attempt: the store may run this function again. What the stored
            # document keeps across checks is carried over, since the post is written whole: the
            # pseudonym it was made with (4.1.8.5), the history's counter and the settled verdict.
            record = copy.deepcopy(built)
            record.post_key = current.post_key
            record.history_seq = current.history_seq
            record.settled_fact_check = current.settled_fact_check
            scored = record.machine is not None
            # Every read before the first write: a new post has no votes, so a verdict's
            # settlement reads the author's record only.
            reads = self.settlement.read(tx, record) if scored else None
            if scored:
                self.posts.apply_score(tx, record, "first_check")
            if reads is not None:
                self.settlement.apply(tx, record, reads)
            tx.put_post(record)
            tx.put_check(replace(check, status="done"))
            return True, record

        return self.store.transaction(close)

    def _close_failed(
        self, check: CheckRecord, error: ServiceError, model_failed: bool = False
    ) -> None:
        """The closing transaction of a check that ends with an error the client is told: the
        pointer cleared (with, when the model failed on the post, the count of such failures) and
        the check failed with the Error body, two writes, only while the post still points to this
        check."""
        model_version = self.settings.model_version

        def close(tx: Transaction) -> bool:
            current = tx.get_post(check.post_id)
            if current is None or current.running_check_id != check.check_id:
                return False
            current.running_check_id = None
            if model_failed:
                # Table 4.9, B.2: counted per model version; another version starts again at 1.
                same = current.failed_model_version == model_version
                current.check_failures = current.check_failures + 1 if same else 1
                current.failed_model_version = model_version
            tx.put_post(current)
            tx.put_check(replace(check, status="failed", error=error.body()))
            return model_failed and current.check_failures == CHECK_FAILURES

        if self.store.transaction(close):
            # Table 4.10: the post has just become check_failed under this model version. Later
            # requests are refused before anything runs, so this is logged once.
            self.metrics.event("check_failed", post_id=check.post_id, model_version=model_version)

    # ------------------------------------------------------------------ GET /checks/{check_id}

    def get_check(self, check_id: str, identity: Identity | None = None) -> dict:
        """The check document as a poller sees it (FR-CL-6). Running within its lease: its stage
        from the clock. Running past it: failed, since the instance that ran it stopped (derived,
        never written). Done: the post's result for the caller. Failed: its error. A check
        answered from the store was never stored, so its id is not_found."""
        check = self.store.get_check(check_id)
        if check is None:
            raise ServiceError("not_found", "No such check.")
        if check.status == "running":
            if not self._expired(check, self.now()):
                return self._running(check)
            interrupted = ServiceError(
                "service_unavailable",
                "The check was interrupted.",
                retry_after=self.settings.service_retry_after_s,
            )
            return self._failed(check, interrupted.body())
        if check.status == "failed":
            return self._failed(check, check.error)
        record = self.store.get_post(check.post_id)
        if not holds_result(record):
            raise ServiceError("not_found", "No such check.")
        return self._answer(check.check_id, record, identity, from_cache=False)

    def typical_seconds(self) -> float | None:
        """The median of this instance's recent checks, to one place (B.3, B.9); None until there
        are five of them."""
        if len(self._durations) < 5:
            return None
        return half_up_places(statistics.median(self._durations), 1)

    def stage(self, check: CheckRecord, now: datetime) -> str:
        """The step a running check is at, from the time since it started and the typical time of
        the steps before the last (4.1.3, B.3); the last one, scoring, lasts until the check
        closes."""
        elapsed = (now - _instant(check.started_at)).total_seconds()
        typical = (
            self.settings.stage_reading_s,
            self.settings.stage_checking_claim_s,
            self.settings.stage_finding_fact_checks_s,
        )
        ends = 0.0
        for stage, seconds in zip(STAGES, typical, strict=False):
            ends += seconds
            if elapsed < ends:
                return stage
        return STAGES[-1]

    def _failed_out(self, record: PostRecord) -> bool:
        return (
            record.check_failures >= CHECK_FAILURES
            and record.failed_model_version == self.settings.model_version
        )

    def _expired(self, check: CheckRecord, now: datetime) -> bool:
        return now - _instant(check.started_at) >= timedelta(seconds=self.settings.check_lease_s)

    def _running(self, check: CheckRecord) -> dict:
        return {
            "check_id": check.check_id,
            "post_id": check.post_id,
            "status": "running",
            "progress": {
                "stage": self.stage(check, self.now()),
                "typical_seconds": self.typical_seconds(),
            },
        }

    @staticmethod
    def _failed(check: CheckRecord, error: dict | None) -> dict:
        return {
            "check_id": check.check_id,
            "post_id": check.post_id,
            "status": "failed",
            "error": error,
        }

    def _answer(self, check_id: str, record: PostRecord, identity, from_cache: bool) -> dict:
        return {
            "check_id": check_id,
            "post_id": record.post["post_id"],
            "status": "done",
            "from_cache": from_cache,
            "result": self.posts.result(record, identity, self.posts.own_vote(record, identity)),
        }

    # ------------------------------------------------------------------ the run

    def _run(
        self, request: CheckRequest, registered: PostRecord, read: ReadPost, deadline: Deadline
    ) -> PostRecord:
        """The steps after the reading (table 4.9), writing nothing: the post as the close will
        store it. Raises GateUnavailable, ModelBusy or ScoreUnavailable when no result can be
        given, and DeadlinePassed when T passed."""
        now = self.now()
        post_id = registered.post["post_id"]
        author = self._author(read.author_handle)
        self._in_time(deadline)
        outcome = self.pipeline.run(read, author, request.override_gate, deadline, now)
        gate = outcome.gate
        first_checked = registered.post.get("first_checked_at") or iso(now)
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
        # Only the user's own "Check anyway" marks a result overridden (table 4.9).
        overridden = gate.status != "pass" and request.override_gate
        record = PostRecord(
            post=post, gate={"status": gate.status, "reason": gate.reason, "overridden": overridden}
        )
        if outcome.machine is None:
            # The gate stopped the check: the post is stored with its gate and no score.
            return record

        machine = outcome.machine
        try:
            # The machine's reasons in whole points (B.9); reasons that cannot share M − 50 are a
            # failed score, as a score that did not arrive is.
            items = machine_points(half_up(machine.m), machine.items)
        except ValueError as error:
            raise ScoreUnavailable("error") from error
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
        record.fact_check = fact_check_snapshot(outcome.fact_check, until.isoformat(), now)
        return record

    def _author(self, handle: str | None) -> AuthorRecord | None:
        """The author's record as the contract has it, for the machine score and the API, from the
        stored record read by key (B.10) outside a transaction: one of the reads of a new post's
        check (4.1.4).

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
