"""What each endpoint does, without HTTP.

The server hides the crowd numbers (FR-VT-5), keeps one running check per post and one run per job
under a lease
in the store (4.2.2), calls every module and external service under a time budget, and degrades as
table 4.9
of the system design says, expressing it in the API rather than hiding it (4.2.3). Every transaction
is a
function that reads first and writes last, so the store can retry it on contention.
"""

import math
import statistics
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta, timezone
from fractions import Fraction

from crowd.blend import blend
from crowd.reputation import judge_votes, reputation, update_author, verdict_from_score

from .audit import (
    CAUSES,
    VERSION,
    ZERO,
    MerkleLog,
    audit_fields,
    entry_hash,
    leaf_hash,
    post_key,
    unix_seconds,
)
from .auth import Identity
from .budget import Budgets, StepFailed, StepTimeout
from .chain import Chain, ChainError, NoChain, NonceUsed, Receipt, Record, Underpriced
from .errors import ApiError
from .ids import text_post_id, x_post_id
from .metrics import Metrics
from .pipeline import (
    FACTORS,
    AuthorRecord,
    GateResult,
    MachineResult,
    Pipeline,
    ReadPost,
    ReasonItem,
    Unreadable,
    text_hash,
)
from .ratelimit import RateLimiter
from .settings import Settings
from .store import AuthorRecord as StoredAuthor
from .store import (
    PostRecord,
    Store,
    Transaction,
    UserRecord,
    VoteRecord,
    new_post_key,
)

# FR-CL-8: reports kept per post; older ones give way.
MAX_REPORTS = 100
# UC-09: a recheck run stops after this many failures in a row and leaves the rest to the next run.
RECHECK_FAILURES_IN_A_ROW = 5
JOBS = ("recheck", "chain_batch", "chain_daily")
# A finished or failed check stays readable for this long (table 4.4), then the TTL policy removes
# it.
CHECK_KEEP_DAYS = 7
# The "day" of a history entry and of a recheck: Asia/Kuala_Lumpur, UTC+8, no daylight saving
# (4.1.4).
MALAYSIA = timezone(timedelta(hours=8))


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def stamp(moment: datetime) -> str:
    """ISO with a fixed six-digit fraction, so that two stamps compare as strings."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def day_of(moment: datetime) -> str:
    return moment.astimezone(MALAYSIA).date().isoformat()


def band(score: int) -> str:
    return "fake" if score < 30 else "uncertain" if score < 70 else "real"


# B.9: when two reasons' fractional parts are equal, the missing point goes to the earlier factor.
TIE_ORDER = {factor: rank for rank, factor in enumerate(FACTORS)}


def half_up(x: float) -> int:
    """`x` to the nearest whole number, an exact half going up (B.9); Python's round() sends 2.5
    to 2. Exact, so a float just under a half, such as 0.49999999999999994, goes down."""
    return math.floor(Fraction(float(x)) + Fraction(1, 2))


def machine_points(m: int, items: list[ReasonItem]) -> list[dict]:
    """The machine's reasons in whole points that add up to `m` minus 50, `m` being M rounded
    (B.9): each effect is rounded down, and the points still missing go one each to the items with
    the largest fractional parts, equal ones in TIE_ORDER (the largest remainder method).

    ValueError when the effects are too far from m − 50 to share it, which items that add up to
    M − 50 before rounding, as MachineScorer's do, never are.
    """
    effects = [float(item.effect) for item in items]
    points = [math.floor(effect) for effect in effects]
    missing = m - 50 - sum(points)
    if not 0 <= missing <= len(items):
        raise ValueError(f"reasons adding up to {sum(effects):g} cannot share {m - 50}")
    largest_first = sorted(
        range(len(items)),
        key=lambda i: (points[i] - effects[i], TIE_ORDER.get(items[i].factor, len(TIE_ORDER)), i),
    )
    for i in largest_first[:missing]:
        points[i] += 1
    return [
        {"factor": item.factor, "effect": point, "label": item.label}
        for item, point in zip(items, points, strict=True)
    ]


def crowd_label(real_share: float, n: int) -> str:
    if n == 0:
        return "No votes yet."
    if real_share >= 60:
        return "Most weighted votes say Real."
    if real_share <= 40:
        return "Most weighted votes say Fake."
    return "Weighted votes are split."


def failure_kind(error: Exception) -> str:
    return "timeout" if isinstance(error, StepTimeout) else "error"


def public(check: dict) -> dict:
    """A check as the API returns it: without the TTL field the store keeps on it (4.1.4)."""
    return {key: value for key, value in check.items() if key != "expires_at"}


class Service:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        pipeline: Pipeline,
        clock=None,
        chain: Chain | None = None,
    ):
        self.settings = settings
        self.store = store
        self.pipeline = pipeline
        self.now = clock or (lambda: datetime.now(UTC))
        self.chain = chain or NoChain()
        self.hmac_key = settings.audit_hmac_key or "crowdtrust-development-key"
        self.limits = RateLimiter()
        self.budgets = Budgets()
        self.metrics = Metrics()
        self._durations: list[float] = []

    # ------------------------------------------------------------------ users

    def user_for(self, identity: Identity | None) -> UserRecord | None:
        if identity is None:
            return None
        user = self.store.get_user(identity.uid)
        if user is None:
            user = UserRecord(
                uid=identity.uid,
                email=identity.email,
                display_name=identity.name if identity.google else None,
                photo_url=identity.picture if identity.google else None,
                created_at=iso(self.now()),
            )
            self.store.put_user(user)
        return user

    def is_new(self, user: UserRecord) -> bool:
        created = datetime.fromisoformat(user.created_at)
        return self.now() - created < timedelta(days=self.settings.new_account_days)

    def me(self, identity: Identity) -> dict:
        user = self.user_for(identity)
        return {
            "uid": user.uid,
            "email": user.email,
            "email_verified": identity.email_verified,
            "display_name": user.display_name,
            "photo_url": user.photo_url,
            "reputation": reputation(user.right, user.wrong),
            "is_new_account": self.is_new(user),
            "created_at": user.created_at,
        }

    # ------------------------------------------------------------------ leases (4.2.2)

    def _claim(
        self,
        key: str,
        lease_s: float,
        on_new: Callable[[Transaction, str], None] | None = None,
    ) -> tuple[str, str | None]:
        """Registers a run under `key` in a transaction of its own; see `_lease`."""
        return self.store.run(lambda tx: self._lease(tx, key, lease_s, on_new))

    def _lease(
        self,
        tx: Transaction,
        key: str,
        lease_s: float,
        on_new: Callable[[Transaction, str], None] | None = None,
    ) -> tuple[str, str | None]:
        """Registers a run under `key` in the store, unless one is running within its lease: then
        (its id, its id).

        An expired lease is taken over (the instance that held it was recycled, 4.2.3). The
        registration, the check it marks as interrupted and what `on_new` writes land in the
        caller's transaction, so a second caller always finds what the first wrote.
        """
        now = self.now()
        running = tx.get_registration(key)
        if running is not None and running["expires_at"] > stamp(now):
            return running["run_id"], running["run_id"]
        if running is not None:
            self.metrics.event("lease_taken_over", kind=key.split(":")[0])
            if key.startswith("check:"):
                tx.put_check(
                    {
                        "check_id": running["run_id"],
                        "post_id": key.removeprefix("check:"),
                        "status": "failed",
                        "error": ApiError(
                            503, "service_unavailable", "The check was interrupted."
                        ).body(),
                        "expires_at": stamp(now + timedelta(days=CHECK_KEEP_DAYS)),
                    }
                )
        run_id = f"{'chk' if key.startswith('check:') else 'run'}_{uuid.uuid4().hex[:12]}"
        tx.put_registration(
            key,
            {"key": key, "run_id": run_id, "expires_at": stamp(now + timedelta(seconds=lease_s))},
        )
        if on_new:
            on_new(tx, run_id)
        return run_id, None

    def _release(self, key: str, run_id: str) -> None:
        def txn(tx: Transaction):
            running = tx.get_registration(key)
            if running is not None and running["run_id"] == run_id:
                tx.delete_registration(key)

        self.store.run(txn)

    # ------------------------------------------------------------------ checks

    def check(self, request, identity: Identity | None, ip: str) -> tuple[int, dict]:
        wait = self.limits.hit(f"checks:{ip}", 30, 60)
        if wait:
            raise ApiError(429, "rate_limited", "Too many checks.", retry_after=wait)
        if request.url is not None:
            post_id = x_post_id(request.url)
            if post_id is None:
                raise ApiError(422, "post_unreadable", "Only X links.", reason="unsupported_link")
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
            run_id, running = self._lease(
                tx,
                key,
                self.settings.check_lease_s,
                lambda t, new: self._progress(new, post_id, "reading", t),
            )
            return ("running" if running else "new"), current, running or run_id

        state, stored, check_id = self.store.run(claim)
        if state == "done":
            fresh = f"chk_{uuid.uuid4().hex[:12]}"
            return 200, self._done(fresh, post_id, stored, identity, from_cache=True)
        if state == "running":
            check = public(self.store.get_check(check_id))
            if check["status"] != "done":
                # Running: poll it (FR-CL-6). Failed: the poll shows the error.
                return 202, check
            # It finished between the two reads: the result, as from the cache.
            fresh = f"chk_{uuid.uuid4().hex[:12]}"
            finished = self.store.get_post(post_id)
            return 200, self._done(fresh, post_id, finished, identity, from_cache=True)

        started = time.monotonic()
        try:
            record = self._score_new(request, post_id, stored, check_id)
            self._durations = (self._durations + [time.monotonic() - started])[-50:]
            return 200, self._done(check_id, post_id, record, identity, from_cache=False)
        except ApiError as error:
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
            self._release(key, check_id)

    def typical_seconds(self) -> float | None:
        return round(statistics.median(self._durations), 1) if len(self._durations) >= 5 else None

    def get_check(self, check_id: str) -> dict:
        check = self.store.get_check(check_id)
        if check is None:
            raise ApiError(404, "not_found", "No such check.")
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

    def _own_vote(self, record: PostRecord, identity: Identity | None) -> VoteRecord | None:
        if identity is None or record.score is None:
            return None
        return self.store.get_vote(record.post["post_id"], identity.uid)

    def _done(self, check_id, post_id, record, identity, from_cache) -> dict:
        check = {
            "check_id": check_id,
            "post_id": post_id,
            "status": "done",
            "from_cache": from_cache,
            "result": self.result_for(record, identity, self._own_vote(record, identity)),
        }
        self.store.put_check(
            {
                **check,
                "result": self.result_for(record, None, None),
                "expires_at": stamp(self.now() + timedelta(days=CHECK_KEEP_DAYS)),
            }
        )
        return check

    def _read(self, request) -> ReadPost:
        """Step 1 of table 4.9: oEmbed under N seconds; a miss is `unavailable`, which says nothing
        about the post.
        """
        if request.text is not None:
            return ReadPost("text", "pasted", None, None, None, request.text.strip())
        try:
            return self.budgets.run(
                "reader",
                lambda: self.pipeline.reader.read(request.url),
                self.settings.external_timeout_s,
            )
        except StepFailed as error:
            if isinstance(error.cause, Unreadable):
                reason = error.cause.reason  # private or deleted: a normal result, not a failure
            else:
                reason = "unavailable"
                self.metrics.event("external_failure", dependency="oembed", kind="error")
        except StepTimeout:
            reason = "unavailable"
            self.metrics.event("external_failure", dependency="oembed", kind="timeout")
        if request.page_text:
            return ReadPost("x", "page_text", request.url, None, None, request.page_text.strip())
        raise ApiError(422, "post_unreadable", "The link can't be read.", reason=reason)

    def _gate(self, text: str) -> tuple[GateResult, bool]:
        """The relevance gate under its budget; a miss counts as pass, and the result is marked
        overridden.
        """
        try:
            result = self.budgets.run(
                "gate", lambda: self.pipeline.gate.check(text), self.settings.gate_timeout_s
            )
            return result, False
        except (StepTimeout, StepFailed) as error:
            self.metrics.event("degraded_check", kind="gate_failed", cause=failure_kind(error))
            return GateResult("pass", None), True

    def _score_new(
        self, request, post_id: str, stored: PostRecord | None, check_id: str
    ) -> PostRecord:
        now = self.now()
        read = self._read(request)
        self._progress(check_id, post_id, "checking_claim")
        gate, gate_failed = self._gate(read.text)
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
        if gate.status != "pass" and not overridden:
            self.store.put_post(record)
            return record

        # The lookup and the model run side by side, so step 5 takes the longer of the two (4.2.4).
        self._progress(check_id, post_id, "scoring")
        facts_future = self.budgets.submit(lambda: self.pipeline.fact_checks.lookup(read))
        author = self._author(read.author_handle)
        machine_future = self.budgets.submit(lambda: self._machine(read, author))
        try:
            machine, items = self.budgets.wait(
                "machine", machine_future, self.settings.external_timeout_s
            )
        except (StepTimeout, StepFailed) as error:
            # A score cannot be missing: the check fails and the client tries again. Its reasons
            # come with it, so they cannot fail on their own (4.1.5).
            self.metrics.event("check_failed", step="machine", kind=failure_kind(error))
            raise ApiError(
                503,
                "service_unavailable",
                "The model did not answer.",
                retry_after=self.settings.service_retry_after_s,
            ) from error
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
        record.reasons_status = "ready"
        record.text_sha256 = machine.text_sha256

        until = (
            datetime.fromisoformat(first_checked) + timedelta(days=self.settings.recheck_days)
        ).date()
        try:
            found = self.budgets.wait("fact_checks", facts_future, self.settings.external_timeout_s)
            searched = True
        except (StepTimeout, StepFailed) as error:
            # Only the fact-check evidence is lost: the post keeps its blended score and is searched
            # again tomorrow.
            found, searched = None, False
            self.metrics.event(
                "external_failure", dependency="fact_check_tools", kind=failure_kind(error)
            )
            self.metrics.event("degraded_check", kind="searched_false")
        record.fact_check = {
            "found": False,
            "applies": False,
            "stance": None,
            "claim_text": None,
            "claimant": None,
            "rating_text": None,
            "mapped_score": None,
            "publisher_name": None,
            "publisher_site": None,
            "review_url": None,
            "review_date": None,
            "next_recheck_at": iso(now + timedelta(days=1)),
            "recheck_until": until.isoformat(),
            "searched": searched,
            "last_searched_at": iso(now) if searched else None,
            **(found or {}),
        }

        def first(tx: Transaction):
            self._apply_score(tx, record, "first_check")
            tx.put_post(record)

        self.store.run(first)
        return record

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
        return AuthorRecord(handle, reputation(true_count, false_count), true_count, false_count)

    def _machine(
        self, read: ReadPost, author: AuthorRecord | None
    ) -> tuple[MachineResult, list[dict]]:
        """Step 5b: the machine score, and its reasons in whole points (B.9).

        A result that breaks the interface counts as a failed score, so that nothing is stored
        that the API could not return: the hash of a text other than the post's (objective O3,
        4.1.5); a factor the contract cannot carry, a factor twice, or more items than factors;
        or reasons that cannot share M − 50.
        """
        machine = self.pipeline.machine.score(read, author)
        if machine.text_sha256 != text_hash(read.text):
            raise ValueError("the machine score's text_sha256 is not the post text's")
        factors = [item.factor for item in machine.items]
        if (
            len(factors) > len(FACTORS)
            or len(set(factors)) < len(factors)
            or not set(factors) <= set(FACTORS)
        ):
            raise ValueError(f"reasons with the factors {factors}: at most one each of {FACTORS}")
        return machine, machine_points(half_up(machine.m), machine.items)

    # ------------------------------------------------------------------ scoring

    def _apply_score(
        self, tx: Transaction, record: PostRecord, cause: str, last: dict | None = None
    ) -> None:
        """Blends M with the vote totals (F6), keeps the derived query fields, and logs a change in
        the history (FR-HS-1), through `tx`.

        `last` is the post's latest history entry, read by the caller before any write: a change
        from votes on the same Malaysian day accumulates on it (FR-HS-2).

        M and the blended index are each rounded once, half up, and the crowd's item is the
        difference of the two (B.9): the blend starts from M unrounded.
        """
        now = self.now()
        m = record.machine["m"]
        unrounded = m if record.m_unrounded is None else record.m_unrounded
        votes = [
            (weight, choice)
            for weight, choice in ((record.real_weight, "real"), (record.fake_weight, "fake"))
            if weight > 0
        ]
        n_votes = record.real_votes + record.fake_votes
        mix = blend(machine_score=unrounded, votes=votes, k=self.settings.crowd_k)
        blended = max(0, min(100, half_up(mix["trust_index"])))
        fc = record.fact_check or {}
        applies = bool(fc.get("applies")) and fc.get("mapped_score") is not None
        trust = fc["mapped_score"] if applies else blended
        before = record.score["trust_index"] if record.score else None
        record.score = {
            "trust_index": trust,
            "band": band(trust),
            "basis": "fact_check" if applies else "blended",
            "blended_index": blended,
            "updated_at": iso(now),
            "model_version": self.settings.model_version,
        }
        record.crowd = {
            "weight_level": mix["weight_level"],
            "low_weight_reason": "no_votes" if n_votes == 0 else mix["low_weight_reason"],
            "weight": round(mix["weight"], 4),
            "real_share": round(mix["real_share"], 1),
            "n_eff": round(mix["n_eff"], 2),
            "real_votes": record.real_votes,
            "fake_votes": record.fake_votes,
            "effect": blended - m,
            "label": crowd_label(mix["real_share"], n_votes),
        }
        record.voting_open = not applies
        record.needs_votes = not applies and band(trust) == "uncertain"
        today = day_of(now)
        record.recheck_active = (
            bool(fc) and not applies and (fc.get("recheck_until") or "") >= today
        )
        # Not searched (the lookup failed): due at the next run; else on the day of next_recheck_at.
        if not record.recheck_active:
            record.recheck_due = None
        elif not fc.get("searched") or not fc.get("next_recheck_at"):
            record.recheck_due = today
        else:
            due = datetime.fromisoformat(fc["next_recheck_at"].replace("Z", "+00:00"))
            record.recheck_due = day_of(due)
        if before == trust and cause != "first_check":
            return
        key = self._post_key(record)
        is_open = last is not None and last.get("entry_hash") is None
        if cause == "votes" and is_open and last["cause"] == "votes" and last["day"] == today:
            # The day's votes accumulate on one open entry (FR-HS-2).
            last.update(
                {
                    "after": trust,
                    "at": iso(now),
                    "machine": m,
                    "real_votes": record.real_votes,
                    "fake_votes": record.fake_votes,
                }
            )
            tx.put_history_entry(last)
            return
        if is_open:
            # Superseded: the open votes entry closes now, with its hash, and never changes again.
            tx.put_history_entry(self._close(last, key))
        record.history_seq += 1
        entry = {
            "post_id": record.post["post_id"],
            "seq": record.history_seq,
            "v": VERSION,
            "post_key": key,
            "at": iso(now),
            "day": today,
            "before": before,
            "after": trust,
            "cause": cause,
            "machine": m,
            "real_votes": record.real_votes,
            "fake_votes": record.fake_votes,
            "prev_hash": last["entry_hash"] if last else ZERO,
            "entry_hash": None,
            "closed_day": None,
            "chain_status": "pending",
            "batch_id": None,
            "tx_hash": None,
            "recorded_at": None,
        }
        if cause != "votes":
            # First scores and verdicts close as they are written (4.1.4); votes close at day's end.
            self._close(entry, key)
        tx.put_history_entry(entry)

    # ------------------------------------------------------------------ the audit trail (4.1.8)

    def _post_key(self, record: PostRecord) -> str:
        return post_key(self.hmac_key, record.post["post_id"], record.k_post)

    def _close(self, entry: dict, key: str) -> dict:
        """Closes an entry: its hash is computed, and from then on it never changes (I4)."""
        entry["post_key"] = key
        entry["entry_hash"] = entry_hash(audit_fields(entry, key))
        entry["closed_day"] = entry["day"]
        return entry

    def _explorer(self, tx_hash: str | None) -> str | None:
        return self.settings.chain_explorer + tx_hash if tx_hash else None

    def audit_day(self, day: str) -> dict:
        """GET /audit/{day}: the leaves the day added to the log, in the log's order, and the day's
        anchor (step four of the outsider's check).
        """
        anchor = self.store.get_day_anchor(day)
        if anchor is None:
            raise ApiError(404, "not_found", "No anchor for that day.")
        leaves = [
            {"post_key": e["post_key"], "seq": e["seq"], "entry_hash": e["entry_hash"]}
            for closed_day in anchor["days"]
            for e in self.store.history_closed_on(closed_day)
        ]
        return {
            "day": day,
            "leaves_before": anchor["leaves_before"],
            "entry_count": anchor["entry_count"],
            "leaves": leaves,
            "merkle_root": anchor["merkle_root"],
            "chain_status": "on_chain" if anchor.get("recorded_at") else "pending",
            "recorded_at": anchor.get("recorded_at"),
            "tx_hash": anchor.get("tx_hash"),
            "explorer_url": self._explorer(anchor.get("tx_hash")),
        }

    # ------------------------------------------------------------------ what a user sees

    def result_for(
        self, record: PostRecord, identity: Identity | None, own: VoteRecord | None
    ) -> dict:
        result = {
            "post": record.post,
            "gate": record.gate,
            "score": record.score,
            "reasons": None,
            "machine": record.machine,
            "fact_check": record.fact_check,
            "crowd": None,
            "reasons_status": record.reasons_status,
        }
        if record.score is None:
            return result
        crowd = record.crowd
        closed = record.score["basis"] == "fact_check"
        shown = own is not None or closed
        items = list(record.items)
        if shown:
            items.append({"factor": "crowd", "effect": crowd["effect"], "label": crowd["label"]})
        result["reasons"] = {"baseline": 50, "items": items}
        if identity is None:
            reason = "signed_out"
        elif closed:
            reason = "verdict_published"
        elif own is not None:
            reason = "already_voted"
        elif not identity.email_verified:
            reason = "email_not_verified"
        else:
            reason = None
        result["crowd"] = {
            "weight_level": crowd["weight_level"],
            "low_weight_reason": crowd["low_weight_reason"],
            **{
                key: crowd[key] if shown else None
                for key in ("weight", "real_share", "n_eff", "real_votes", "fake_votes")
            },
            "user_vote": own.choice if own else None,
            "can_vote": reason is None,
            "cannot_vote_reason": reason,
        }
        return result

    def _existing(self, post_id: str) -> PostRecord:
        record = self.store.get_post(post_id)
        if record is None:
            raise ApiError(404, "not_found", "No such post.")
        return record

    def get_post(self, post_id: str, identity: Identity | None) -> dict:
        record = self._existing(post_id)
        self.user_for(identity)
        return self.result_for(record, identity, self._own_vote(record, identity))

    # ------------------------------------------------------------------ feedback (FR-CL-7, FR-CL-8)

    def rate_explanation(self, post_id: str, helpful: bool, ip: str) -> None:
        """Was this explanation helpful? Two counts per post, nothing about who answered."""
        wait = self.limits.hit(f"helpful:{ip}", 30, 60)
        if wait:
            raise ApiError(429, "rate_limited", "Too many answers.", retry_after=wait)

        def txn(tx: Transaction):
            record = tx.get_post(post_id)
            if record is None:
                raise ApiError(404, "not_found", "No such post.")
            record.helpful["helpful" if helpful else "not_helpful"] += 1
            tx.put_post(record)

        self.store.run(txn)

    def report_problem(self, post_id: str, problem: str, details: str, ip: str) -> None:
        """Report a problem: kept with the post for the team (UC-14), MAX_REPORTS at most."""
        wait = self.limits.hit(f"reports:{ip}", 10, 60)
        if wait:
            raise ApiError(429, "rate_limited", "Too many reports.", retry_after=wait)

        def txn(tx: Transaction):
            record = tx.get_post(post_id)
            if record is None:
                raise ApiError(404, "not_found", "No such post.")
            record.reports.append({"problem": problem, "details": details, "at": iso(self.now())})
            del record.reports[:-MAX_REPORTS]
            tx.put_post(record)

        self.store.run(txn)

    def history(self, post_id: str) -> dict:
        record = self._existing(post_id)
        entries = [
            {
                "v": VERSION,
                "seq": e["seq"],
                "at": e["at"],
                "day": e["day"],
                "before": e["before"],
                "after": e["after"],
                "cause": e["cause"],
                "machine": e["machine"],
                "prev_hash": e["prev_hash"],
                "entry_hash": e["entry_hash"],
                "chain_status": e["chain_status"],
                "recorded_at": e.get("recorded_at"),
                "tx_hash": e.get("tx_hash"),
                "explorer_url": self._explorer(e.get("tx_hash")),
            }
            for e in reversed(self.store.history_of(post_id))
        ]
        return {"post_id": post_id, "post_key": self._post_key(record), "entries": entries}

    # ------------------------------------------------------------------ votes

    def vote(self, post_id: str, choice: str, identity: Identity) -> dict:
        if not identity.email_verified:
            raise ApiError(403, "email_not_verified", "Verify the email first.")
        for key, limit, window in (
            (f"votes:min:{identity.uid}", 10, 60),
            (f"votes:day:{identity.uid}", 100, 86400),
        ):
            wait = self.limits.hit(key, limit, window)
            if wait:
                raise ApiError(429, "rate_limited", "Too many votes.", retry_after=wait)
        user = self.user_for(identity)

        def txn(tx: Transaction):
            # Three reads (the post, this account's vote, the day's entry), then three writes
            # (4.1.4).
            record = tx.get_post(post_id)
            if record is None or record.score is None:
                raise ApiError(404, "not_found", "No such post.")
            if record.score["basis"] == "fact_check":
                raise ApiError(409, "voting_closed", "A verdict is published.")
            if tx.get_vote(post_id, user.uid) is not None:
                raise ApiError(409, "already_voted", "One vote per post.")
            last = tx.get_history_entry(post_id, record.history_seq) if record.history_seq else None
            standing = reputation(user.right, user.wrong)
            weight = min(standing, self.settings.new_account_cap) if self.is_new(user) else standing
            vote = VoteRecord(post_id, user.uid, choice, weight, iso(self.now()), standing)
            if choice == "real":
                record.real_weight += weight
                record.real_votes += 1
            else:
                record.fake_weight += weight
                record.fake_votes += 1
            self._apply_score(tx, record, "votes", last)
            tx.put_vote(vote)
            tx.put_post(record)
            return record, vote

        record, vote = self.store.run(txn)
        result = self.result_for(record, identity, vote)
        return {
            "post_id": post_id,
            "vote": choice,
            "score": result["score"],
            "reasons": result["reasons"],
            "crowd": result["crowd"],
        }

    def my_votes(self, identity: Identity) -> dict:
        votes = []
        for own in sorted(
            self.store.votes_of_user(identity.uid), key=lambda v: v.cast_at, reverse=True
        ):
            record = self.store.get_post(own.post_id)
            if record is None or record.score is None:
                continue
            votes.append(
                {
                    "post_id": own.post_id,
                    "vote": own.choice,
                    "cast_at": own.cast_at,
                    "author_handle": record.post["author_handle"],
                    "text": record.post["text"],
                    "trust_index": record.score["trust_index"],
                    "band": record.score["band"],
                }
            )
        return {"votes": votes}

    def delete_me(self, identity: Identity, delete_identity) -> None:
        """FR-VT-6, FR-HS-5: personal data goes; votes stay, under an anonymous key, in this order:
        the votes, the account's record, then the identity.
        """
        self.store.anonymise_votes(identity.uid)
        self.store.delete_user(identity.uid)
        delete_identity(identity.uid)

    def needs_votes(self, limit: int) -> dict:
        """FR-OP-2: uncertain posts with few votes, fewest first, no published verdict."""
        return {
            "posts": [
                {
                    "post_id": r.post["post_id"],
                    "author_handle": r.post["author_handle"],
                    "text": r.post["text"],
                    "trust_index": r.score["trust_index"],
                    "band": r.score["band"],
                }
                for r in self.store.posts_needing_votes(limit)
            ]
        }

    # ------------------------------------------------------------------ health and the scheduled
    # jobs

    def health(self) -> dict:
        """GET /healthz: the startup probe and the uptime check (4.1.9, 4.2.5)."""
        ready = getattr(self.pipeline.machine, "ready", lambda: True)()
        return {
            "status": "maintenance" if self.settings.maintenance_mode else "ok",
            "version": self.settings.model_version,
            "model_loaded": bool(ready),
        }

    def run_job(self, job: str, **params) -> dict:
        """One run of a scheduled job (UC-09, UC-10), under a lease the length of the scheduler's
        attempt deadline.

        A second trigger while a run holds the lease gets 409 already_running; the scheduler retries
        later, and the work already done is not repeated because every step is idempotent (4.2.2).
        """
        key = f"job:{job}"
        run_id, running = self._claim(key, self.settings.task_lease_s)
        if running is not None:
            raise ApiError(409, "already_running", f"The previous {job} run has not finished.")
        started = self.now()
        try:
            runner = {
                "recheck": self._recheck,
                "chain_batch": self._chain_batch,
                "chain_daily": self._chain_daily,
            }[job]
            processed, failed, extra = runner(**params)
        finally:
            self._release(key, run_id)
        return {
            "job": job,
            "started_at": iso(started),
            "finished_at": iso(self.now()),
            "processed": processed,
            "failed": failed,
            **extra,
        }

    def _recheck(self) -> tuple[int, int, dict]:
        """UC-09: posts without a verdict are searched again, oldest due first, `recheck_batch` at
        most per run.

        A lookup that fails leaves the post not searched; five failures in a row end the run. A
        verdict that applies sets the Trust Index through the rating table (FR-FC-3) and updates
        the author's and the voters' reputation, counting only votes cast before it (FR-CR-4,
        FR-CR-5).
        """
        due = self.store.posts_due_for_recheck(day_of(self.now()), self.settings.recheck_batch)
        processed = failed = in_a_row = 0
        for record in due:
            if in_a_row >= RECHECK_FAILURES_IN_A_ROW:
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
                found = self.budgets.run(
                    "fact_checks",
                    lambda post=read: self.pipeline.fact_checks.lookup(post),
                    self.settings.external_timeout_s,
                )
            except (StepTimeout, StepFailed) as error:
                failed += 1
                in_a_row += 1
                self.metrics.event(
                    "external_failure", dependency="fact_check_tools", kind=failure_kind(error)
                )
                continue
            in_a_row = 0

            def apply(tx: Transaction, post_id=post["post_id"], found=found):
                record = tx.get_post(post_id)
                if record is None:
                    return None
                fc = {
                    **record.fact_check,
                    "searched": True,
                    "last_searched_at": iso(self.now()),
                    **(found or {}),
                }
                applies = bool(fc.get("applies")) and fc.get("mapped_score") is not None
                if not applies:
                    fc["next_recheck_at"] = iso(self.now() + timedelta(days=1))
                record.fact_check = fc
                seq = record.history_seq
                last = tx.get_history_entry(post_id, seq) if seq else None
                self._apply_score(tx, record, "fact_check", last)
                tx.put_post(record)
                return record if applies else None

            verdict_record = self.store.run(apply)
            if verdict_record is not None:
                self._reputation_after_verdict(verdict_record)
            processed += 1
        left = max(0, len(due) - processed - failed)
        return processed, failed + left, {}

    def _reputation_after_verdict(self, record: PostRecord) -> None:
        """FR-CR-4, FR-CR-5 (F7): the voters who matched the verdict gain, the others lose, counting
        only votes cast before it was published; the author's record takes the verdict too.
        """
        fc = record.fact_check or {}
        verdict = verdict_from_score(fc.get("mapped_score"))
        if verdict is None:
            return
        published = f"{fc['review_date']}T00:00:00Z" if fc.get("review_date") else iso(self.now())
        votes = [
            (v.uid, v.choice, v.cast_at)
            for v in self.store.votes_of_post(record.post["post_id"])
            if v.uid
        ]
        right, wrong = judge_votes(votes, verdict, published)
        for uids, field in ((right, "right"), (wrong, "wrong")):
            for uid in uids:

                def bump(tx: Transaction, uid=uid, field=field):
                    user = tx.get_user(uid)
                    if user is not None:
                        setattr(user, field, getattr(user, field) + 1)
                        tx.put_user(user)

                self.store.run(bump)
        handle = record.post.get("author_handle")
        if handle:

            def author(tx: Transaction):
                current = tx.get_author(handle) or StoredAuthor(handle)
                true_count, false_count = update_author(
                    current.true_count, current.false_count, verdict
                )
                current.true_count, current.false_count = true_count, false_count
                current.right, current.wrong = true_count, false_count
                tx.put_author(current)

            self.store.run(author)

    # ------------------------------------------------------------------ the chain (UC-10, 4.2.2)

    def _chain_batch(self) -> tuple[int, int, dict]:
        """About every 15 minutes: earlier batches are settled, then the pending first scores and
        verdicts go to the chain in batches of `chain_batch_size` (FR-HS-6).
        """
        self._balance_check()
        replaced = self._settle_batches()
        sent, left, tx_hashes = self._send_pending(("first_check", "fact_check"))
        return sent, left, {"tx_hashes": replaced + tx_hashes}

    def _chain_daily(self, day: str | None = None) -> tuple[int, int, dict]:
        """Once a day, at 00:10 Asia/Kuala_Lumpur, for `day` (yesterday by default): the open vote
        entries up to that day are closed, every closed entry not yet anchored joins the Merkle log
        and the root is recorded (FR-HS-7), and the closed vote entries go to the chain (FR-HS-6).

        Safe to repeat: a day's root is determined by its entries, a batch already sent is not sent
        again, and days the task missed are caught up by the next run.
        """
        target = day or day_of(self.now() - timedelta(days=1))
        self._balance_check()
        anchor = self._anchor(target)
        replaced = self._settle_batches()
        sent, left, tx_hashes = self._send_pending(("votes",))
        if anchor.get("batch_id") is None:
            try:
                tx_hashes.append(self._send_day(anchor))
            except ChainError as error:
                self._chain_failed(error)
        extra = {"tx_hashes": replaced + tx_hashes, "merkle_root": anchor["merkle_root"]}
        return sent, left, extra

    def _anchor(self, day: str) -> dict:
        """The day's anchor: the previous anchor's log plus the leaves of every day since, each
        day's leaves in (post_key, seq) order, once the open vote entries of those days are closed
        (4.2.4). An anchor already on the chain stands as it is.
        """
        existing = self.store.get_day_anchor(day)
        if existing is not None and existing.get("tx_hash"):
            return existing
        previous = self.store.latest_anchor_before(day)
        if previous is not None:
            log = MerkleLog.from_hex(previous["entry_count"], previous["subtree_hashes"])
            first = datetime.fromisoformat(previous["day"]).date() + timedelta(days=1)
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
                log.append(leaf_hash(entry["entry_hash"]))
            if leaves:
                days.append(label)
            current += timedelta(days=1)
        anchor = {
            "day": day,
            "days": days,
            "leaves_before": previous["entry_count"] if previous else 0,
            "entry_count": log.count,
            "merkle_root": log.root().hex(),
            "subtree_hashes": log.to_hex(),
            "computed_at": iso(self.now()),
            "batch_id": None,
            "tx_hash": None,
            "recorded_at": None,
        }
        self.store.put_day_anchor(anchor)
        return anchor

    def _close_votes_of(self, day: str) -> int:
        """Closes the open vote entries of `day`, each in its own transaction; a vote still merging
        into one is retried by the store's conflict detection and lands on a new entry.
        """
        closed = 0
        for entry in self.store.history_on_day(day, "votes"):
            if entry.get("entry_hash") is not None:
                continue

            def close(tx: Transaction, post_id=entry["post_id"], seq=entry["seq"]):
                current = tx.get_history_entry(post_id, seq)
                if current is None or current.get("entry_hash") is not None:
                    return False
                record = tx.get_post(post_id)
                key = current.get("post_key") or self._post_key(record)
                tx.put_history_entry(self._close(current, key))
                return True

            closed += int(self.store.run(close))
        return closed

    def _send_pending(self, causes: tuple[str, ...]) -> tuple[int, int, list[str]]:
        """The closed entries of these causes without a batch, oldest first, in batches; a batch
        that fails ends the run and the rest wait for the next one (table 4.9).
        """
        entries = [
            e
            for e in self.store.pending_history(causes)
            if e.get("entry_hash") and not e.get("batch_id")
        ]
        entries.sort(key=lambda e: (e["at"], e["post_id"], e["seq"]))
        sent, tx_hashes = 0, []
        size = self.settings.chain_batch_size
        for start in range(0, len(entries), size):
            chunk = entries[start : start + size]
            try:
                tx_hashes.append(self._send_batch(chunk))
            except ChainError as error:
                self._chain_failed(error)
                break
            sent += len(chunk)
        return sent, len(entries) - sent, tx_hashes

    def _send_batch(self, entries: list[dict]) -> str:
        records = [
            {
                "post_key": e["post_key"],
                "trust_index": e["after"],
                "machine": e["machine"],
                "real_votes": e["real_votes"],
                "fake_votes": e["fake_votes"],
                "cause": CAUSES[e["cause"]],
                "at": unix_seconds(e["at"]),
                "entry_hash": e["entry_hash"],
            }
            for e in entries
        ]
        keys = [{"post_id": e["post_id"], "seq": e["seq"]} for e in entries]
        batch = self._sign({"kind": "batch", "records": records, "keys": keys})
        self._update_targets(batch, {"batch_id": batch["batch_id"], "tx_hash": batch["tx_hash"]})
        self._resend(batch)
        return batch["tx_hash"]

    def _send_day(self, anchor: dict) -> str:
        payload = {
            "kind": "day",
            "anchor_day": anchor["day"],
            "day": int(anchor["day"].replace("-", "")),
            "count": anchor["entry_count"],
            "root": anchor["merkle_root"],
        }
        batch = self._sign(payload)
        self._update_targets(batch, {"batch_id": batch["batch_id"], "tx_hash": batch["tx_hash"]})
        anchor.update({"batch_id": batch["batch_id"], "tx_hash": batch["tx_hash"]})
        self._resend(batch)
        return batch["tx_hash"]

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
                entry = self.store.get_history_entry(key["post_id"], key["seq"])
                if entry is not None and entry.get("batch_id") in (None, batch["batch_id"]):
                    self.store.put_history_entry({**entry, **changes})
        else:
            anchor = self.store.get_day_anchor(batch["payload"]["anchor_day"])
            if anchor is not None and anchor.get("batch_id") in (None, batch["batch_id"]):
                self.store.put_day_anchor({**anchor, **changes})

    def _settle_batches(self) -> list[str]:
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
                self._chain_failed(error)
                break
        return replaced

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

    def _balance_check(self) -> None:
        """Table 4.10: the recorder's wallet below the threshold is one warning per run."""
        try:
            balance = self.chain.balance_wei()
        except ChainError:
            return
        if balance < self.settings.chain_low_balance_wei:
            self.metrics.event("chain_balance_low", balance_wei=balance)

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

    def _chain_failed(self, error: ChainError) -> None:
        self.metrics.event("external_failure", dependency="chain", kind="error")
