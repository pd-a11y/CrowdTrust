"""What each endpoint does, without HTTP. The server hides the crowd numbers (FR-VT-5)."""

import statistics
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

from crowd.blend import blend
from crowd.reputation import reputation

from .auth import Identity
from .errors import ApiError
from .ids import text_post_id, x_post_id
from .pipeline import Pipeline, ReadPost, Unreadable
from .ratelimit import RateLimiter
from .settings import Settings
from .store import MemoryStore, PostRecord, UserRecord, VoteRecord

# FR-CL-8: reports kept per post; older ones give way.
MAX_REPORTS = 100


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def band(score: int) -> str:
    return "fake" if score < 30 else "uncertain" if score < 70 else "real"


def crowd_label(real_share: float, n: int) -> str:
    if n == 0:
        return "No votes yet."
    if real_share >= 60:
        return "Most weighted votes say Real."
    if real_share <= 40:
        return "Most weighted votes say Fake."
    return "Weighted votes are split."


class Service:
    def __init__(self, settings: Settings, store: MemoryStore, pipeline: Pipeline, clock=None):
        self.settings = settings
        self.store = store
        self.pipeline = pipeline
        self.now = clock or (lambda: datetime.now(UTC))
        self.limits = RateLimiter()
        self._running: dict[str, str] = {}
        self._running_lock = threading.Lock()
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

        stored = self.store.get_post(post_id)
        rescore = request.override_gate and stored is not None and stored.score is None
        if stored is not None and not rescore:
            check_id = f"chk_{uuid.uuid4().hex[:12]}"
            return 200, self._done(check_id, post_id, stored, identity, from_cache=True)

        with self._running_lock:
            running = self._running.get(post_id)
            if running is None:
                check_id = f"chk_{uuid.uuid4().hex[:12]}"
                self._running[post_id] = check_id
        if running is not None:
            return 202, self.store.get_check(running)

        started = time.monotonic()
        self.store.put_check(
            {
                "check_id": check_id,
                "post_id": post_id,
                "status": "running",
                "progress": {"stage": "reading", "typical_seconds": self.typical_seconds()},
            }
        )
        try:
            record = self._score_new(request, post_id, stored)
            self._durations = (self._durations + [time.monotonic() - started])[-50:]
            return 200, self._done(check_id, post_id, record, identity, from_cache=False)
        except ApiError as error:
            self.store.put_check(
                {
                    "check_id": check_id,
                    "post_id": post_id,
                    "status": "failed",
                    "error": error.body(),
                }
            )
            raise
        finally:
            with self._running_lock:
                self._running.pop(post_id, None)

    def typical_seconds(self) -> float | None:
        return round(statistics.median(self._durations), 1) if len(self._durations) >= 5 else None

    def get_check(self, check_id: str) -> dict:
        check = self.store.get_check(check_id)
        if check is None:
            raise ApiError(404, "not_found", "No such check.")
        return check

    def _done(self, check_id, post_id, record, identity, from_cache) -> dict:
        check = {
            "check_id": check_id,
            "post_id": post_id,
            "status": "done",
            "from_cache": from_cache,
            "result": self.result_for(record, self.user_for(identity), identity),
        }
        self.store.put_check({**check, "result": self.result_for(record, None, None)})
        return check

    def _read(self, request, post_id: str) -> ReadPost:
        if request.text is not None:
            return ReadPost("text", "pasted", None, None, None, request.text.strip())
        try:
            return self.pipeline.reader.read(request.url)
        except Unreadable as unreadable:
            if request.page_text:
                return ReadPost(
                    "x", "page_text", request.url, None, None, request.page_text.strip()
                )
            raise ApiError(
                422, "post_unreadable", "The link can't be read.", reason=unreadable.reason
            ) from unreadable

    def _score_new(self, request, post_id: str, stored: PostRecord | None) -> PostRecord:
        now = self.now()
        read = self._read(request, post_id)
        gate = self.pipeline.gate.check(read.text)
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
            gate={"status": gate.status, "reason": gate.reason, "overridden": overridden},
        )
        if gate.status != "pass" and not overridden:
            self.store.put_post(record)
            return record

        machine = self.pipeline.machine.score(read)
        record.machine = {
            "m": machine.m,
            "c": machine.c,
            "s": machine.s,
            "author": machine.author,
            "website_rating": machine.website_rating,
        }
        record.items = machine.items
        until = (
            datetime.fromisoformat(first_checked) + timedelta(days=self.settings.recheck_days)
        ).date()
        found = self.pipeline.fact_checks.lookup(read)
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
            "searched": True,
            "last_searched_at": iso(now),
            **(found or {}),
        }
        with self.store.transaction():
            self._rescore(record, "first_check")
            self.store.put_post(record)
        return record

    # ------------------------------------------------------------------ scoring

    def _rescore(self, record: PostRecord, cause: str) -> None:
        """Blends M with the votes (F6) and logs a change in the history (FR-HS-1)."""
        m = record.machine["m"]
        votes = [(v.weight, v.choice) for v in record.votes.values()]
        mix = blend(machine_score=m, votes=votes)
        blended = max(0, min(100, round(mix["trust_index"])))
        fc = record.fact_check or {}
        applies = bool(fc.get("applies")) and fc.get("mapped_score") is not None
        trust = fc["mapped_score"] if applies else blended
        before = record.score["trust_index"] if record.score else None
        record.score = {
            "trust_index": trust,
            "band": band(trust),
            "basis": "fact_check" if applies else "blended",
            "blended_index": blended,
            "updated_at": iso(self.now()),
            "model_version": self.settings.model_version,
        }
        record.crowd = {
            "weight_level": mix["weight_level"],
            "low_weight_reason": "no_votes" if not votes else mix["low_weight_reason"],
            "weight": round(mix["weight"], 4),
            "real_share": round(mix["real_share"], 1),
            "n_eff": round(mix["n_eff"], 2),
            "real_votes": sum(1 for v in record.votes.values() if v.choice == "real"),
            "fake_votes": sum(1 for v in record.votes.values() if v.choice == "fake"),
            "effect": blended - m,
            "label": crowd_label(mix["real_share"], len(votes)),
        }
        if before == trust and cause != "first_check":
            return
        today = self.now().date().isoformat()
        last = record.history[-1] if record.history else None
        if cause == "votes" and last and last["cause"] == "votes" and last["at"][:10] == today:
            last["after"] = trust
            last["at"] = iso(self.now())
            return
        record.history.append(
            {
                "at": iso(self.now()),
                "before": before,
                "after": trust,
                "cause": cause,
                "chain_status": "pending",
                "recorded_at": None,
                "tx_hash": None,
                "explorer_url": None,
            }
        )

    # ------------------------------------------------------------------ what a user sees

    def result_for(
        self, record: PostRecord, user: UserRecord | None, identity: Identity | None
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
        own = record.votes.get(user.uid) if user else None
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
        return self.result_for(self._existing(post_id), self.user_for(identity), identity)

    # ------------------------------------------------------------------ feedback (FR-CL-7, FR-CL-8)

    def rate_explanation(self, post_id: str, helpful: bool, ip: str) -> None:
        """Was this explanation helpful? Two counts per post, nothing about who answered."""
        wait = self.limits.hit(f"helpful:{ip}", 30, 60)
        if wait:
            raise ApiError(429, "rate_limited", "Too many answers.", retry_after=wait)
        with self.store.transaction():
            record = self._existing(post_id)
            record.helpful["helpful" if helpful else "not_helpful"] += 1
            self.store.put_post(record)

    def report_problem(self, post_id: str, problem: str, details: str, ip: str) -> None:
        """Report a problem: kept with the post for the team (UC-14), MAX_REPORTS at most."""
        wait = self.limits.hit(f"reports:{ip}", 10, 60)
        if wait:
            raise ApiError(429, "rate_limited", "Too many reports.", retry_after=wait)
        with self.store.transaction():
            record = self._existing(post_id)
            record.reports.append({"problem": problem, "details": details, "at": iso(self.now())})
            del record.reports[:-MAX_REPORTS]
            self.store.put_post(record)

    def history(self, post_id: str) -> dict:
        record = self.store.get_post(post_id)
        if record is None:
            raise ApiError(404, "not_found", "No such post.")
        return {"post_id": post_id, "entries": list(reversed(record.history))}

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
        with self.store.transaction():
            record = self.store.get_post(post_id)
            if record is None or record.score is None:
                raise ApiError(404, "not_found", "No such post.")
            if record.score["basis"] == "fact_check":
                raise ApiError(409, "voting_closed", "A verdict is published.")
            if user.uid in record.votes:
                raise ApiError(409, "already_voted", "One vote per post.")
            weight = reputation(user.right, user.wrong)
            if self.is_new(user):
                weight = min(weight, self.settings.new_account_cap)
            record.votes[user.uid] = VoteRecord(choice, weight, iso(self.now()))
            self._rescore(record, "votes")
            self.store.put_post(record)
        result = self.result_for(record, user, identity)
        return {
            "post_id": post_id,
            "vote": choice,
            "score": result["score"],
            "reasons": result["reasons"],
            "crowd": result["crowd"],
        }

    def my_votes(self, identity: Identity) -> dict:
        votes = []
        for record in self.store.all_posts():
            own = record.votes.get(identity.uid)
            if own:
                votes.append(
                    {
                        "post_id": record.post["post_id"],
                        "vote": own.choice,
                        "cast_at": own.cast_at,
                        "author_handle": record.post["author_handle"],
                        "text": record.post["text"],
                        "trust_index": record.score["trust_index"],
                        "band": record.score["band"],
                    }
                )
        return {"votes": sorted(votes, key=lambda v: v["cast_at"], reverse=True)}

    def delete_me(self, identity: Identity, delete_identity) -> None:
        """FR-VT-6, FR-HS-5: personal data goes; votes stay, under an anonymous key."""
        with self.store.transaction():
            for record in self.store.all_posts():
                own = record.votes.pop(identity.uid, None)
                if own:
                    record.votes[f"deleted:{uuid.uuid4().hex}"] = own
                    self.store.put_post(record)
            self.store.delete_user(identity.uid)
        delete_identity(identity.uid)

    def needs_votes(self, limit: int) -> dict:
        """FR-OP-2: uncertain posts with few votes, fewest first, no published verdict."""
        posts = [
            r
            for r in self.store.all_posts()
            if r.score and r.score["band"] == "uncertain" and r.score["basis"] == "blended"
        ]
        posts.sort(key=lambda r: (len(r.votes), r.post["first_checked_at"]))
        return {
            "posts": [
                {
                    "post_id": r.post["post_id"],
                    "author_handle": r.post["author_handle"],
                    "text": r.post["text"],
                    "trust_index": r.score["trust_index"],
                    "band": r.score["band"],
                }
                for r in posts[:limit]
            ]
        }
