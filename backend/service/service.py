"""What each endpoint does, without HTTP: the Service facade of figure 4.4, one method per public
operation and per internal job, each handed to the box of figure 4.1's service layer that does it.

The server hides the crowd numbers (FR-VT-5), keeps one running check per post and one run per job
under a lease in the store (4.2.2), calls every module and external service under a time budget
through the pipeline, and degrades as table 4.9 of the system design says, expressing it in the
API rather than hiding it (4.2.3). Every transaction is a function that reads first and writes
last, so the store can retry it on contention.
"""

from collections.abc import Callable
from datetime import UTC, datetime

from ..adapters.store import Store
from ..metrics import Metrics
from ..pipeline.budget import Deadline
from ..pipeline.chain_recorder import ChainRecorder
from ..pipeline.interfaces import CheckRequest
from ..pipeline.pipeline import Pipeline
from ..settings import Settings
from .account import Accounts
from .base import Deps
from .check import Checks
from .daily_report import DailyReports, PostReport
from .explanation import Explanations
from .identity import Identity
from .jobs import Jobs
from .leases import Leases
from .posts import Posts
from .removal import Removals
from .settlement import Corrections
from .voiding import Voiding
from .vote import Votes


def _no_identity_provider(uid: str) -> None:
    raise RuntimeError("no identity provider was given to delete the account from")


class Service:
    """The facade of figure 4.4. Routes call these methods and nothing else of the service layer;
    each method hands the call to the use case that owns it (check.py, posts.py, vote.py,
    account.py, jobs.py, daily_report.py, settlement.py, removal.py, voiding.py)."""

    def __init__(
        self,
        settings: Settings,
        store: Store,
        pipeline: Pipeline,
        recorder: ChainRecorder,
        clock: Callable[[], datetime] | None = None,
        metrics: Metrics | None = None,
        delete_identity: Callable[[str], None] | None = None,
    ):
        self.settings = settings
        self.store = store
        self.pipeline = pipeline
        self.recorder = recorder
        self.now = clock or (lambda: datetime.now(UTC))
        self.metrics = metrics or Metrics()
        deps = Deps(
            settings,
            store,
            pipeline,
            recorder,
            self.now,
            self.metrics,
            delete_identity or _no_identity_provider,
        )
        self.posts = Posts(deps)
        self.accounts = Accounts(deps, self.posts)
        self.leases = Leases(deps)
        self.checks = Checks(deps, self.posts)
        self.votes = Votes(deps, self.posts, self.accounts)
        self.daily_reports = DailyReports(deps)
        self.jobs = Jobs(deps, self.posts, self.leases, self.daily_reports)
        self.explanations = Explanations(deps, self.posts)
        self.corrections = Corrections(deps, self.posts)
        self.removals = Removals(deps)
        self.voiding = Voiding(deps, self.posts, self.accounts)

    # ------------------------------------------------------------------ Check
    # register, run the pipeline, store the result, close

    def check(
        self, request: CheckRequest, identity: Identity | None, deadline: Deadline | None = None
    ) -> dict:
        return self.checks.check(request, identity, deadline)

    def get_check(self, check_id: str, identity: Identity | None = None) -> dict:
        return self.checks.get_check(check_id, identity)

    def typical_seconds(self) -> float | None:
        return self.checks.typical_seconds()

    # ------------------------------------------------------------------ Posts and history
    # stored result; append-only history; feedback and reports; the word-level explanation

    def get_post(self, post_id: str, identity: Identity | None) -> dict:
        return self.posts.get_post(post_id, identity)

    def history(self, post_id: str) -> dict:
        return self.posts.history(post_id)

    def audit_day(self, day: str) -> dict:
        return self.posts.audit_day(day)

    def needs_votes(self, limit: int) -> dict:
        return self.posts.needs_votes(limit)

    def rate_explanation(self, post_id: str, helpful: bool, identity: Identity | None) -> None:
        return self.posts.rate_explanation(post_id, helpful, identity)

    def report_problem(self, post_id: str, option: str, note: str) -> None:
        return self.posts.report_problem(post_id, option, note)

    def explanation(self, post_id: str) -> dict:
        return self.explanations.explanation(post_id)

    def problem_reports(self, option: str | None = None, since: str | None = None) -> list[dict]:
        """The stored reports for the person on call, read by a script; no route (UC-14)."""
        return self.posts.problem_reports(option, since)

    # ------------------------------------------------------------------ Vote
    # one transaction: vote, new score, today's entry

    def vote(self, post_id: str, choice: str, identity: Identity) -> dict:
        return self.votes.vote(post_id, choice, identity)

    def my_votes(self, identity: Identity) -> dict:
        return self.votes.my_votes(identity)

    # ------------------------------------------------------------------ Account
    # consent, me, my votes, delete

    def consent(self, version: str, identity: Identity) -> None:
        return self.accounts.consent(version, identity)

    def me(self, identity: Identity) -> dict:
        return self.accounts.me(identity)

    def delete_me(self, identity: Identity) -> None:
        return self.accounts.delete_me(identity)

    # ------------------------------------------------------------------ Internal jobs
    # recheck, chain batch, chain daily

    def recheck(self) -> dict:
        return self.jobs.run("recheck", self.jobs.recheck)

    def chain_batch(self) -> dict:
        return self.jobs.run("chain_batch", self.jobs.chain_batch)

    def chain_daily(self, day: str | None = None) -> dict:
        return self.jobs.run("chain_daily", self.jobs.chain_daily, day=day)

    # ------------------------------------------------------------------ Suspicious votes
    # the daily report, read again by an administrator's script; no route (4.1.7, C.2)

    def suspicious_votes(self, day: str) -> list[PostReport]:
        return self.daily_reports.report(day)

    # ------------------------------------------------------------------ Voiding
    # an administrator's operation after checking the report (4.1.7, C.2): a script, no route

    def void_accounts(self, uids: list[str]) -> dict:
        return self.voiding.void(uids)

    def preview_void(self, uids: list[str]) -> dict:
        return self.voiding.preview(uids)

    # ------------------------------------------------------------------ Corrections
    # an administrator's operation (4.2.5; docs/runbook.md, section 6): a script calls it, no route

    def correct_fact_check(self, post_id: str) -> dict:
        return self.corrections.correct(post_id)

    def preview_correction(self, post_id: str) -> dict:
        return self.corrections.preview(post_id)

    # ------------------------------------------------------------------ Removal
    # an administrator's operations, run through a script; no route reaches them (UC-12, C.2)

    def erasure(self, post_id: str) -> dict | None:
        return self.removals.erasure(post_id)

    def erasures_of_author(self, handle: str) -> list[dict]:
        return self.removals.erasures_of_author(handle)

    def erase_post(self, post_id: str) -> dict:
        return self.removals.erase_post(post_id)

    def remove_author(self, handle: str) -> dict:
        return self.removals.remove_author(handle)

    # ------------------------------------------------------------------ health

    def health(self) -> dict:
        """GET /health: the startup probe and the uptime check (4.1.9, 4.2.5). The API answers 503
        while `model_loaded` is false, so a starting instance takes no traffic."""
        ready = getattr(self.pipeline.machine, "ready", lambda: True)()
        return {
            "status": "maintenance" if self.settings.maintenance_mode else "ok",
            "version": self.settings.model_version,
            "model_loaded": bool(ready),
        }
