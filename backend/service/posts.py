"""Posts and history (figure 4.1, service layer): the stored result as a viewer sees it, the
append-only history and the day's audit, feedback, and the scoring transaction step that every
change of a score goes through."""

from datetime import datetime

from ..adapters.store import PostRecord, Transaction, VoteRecord
from ..pipeline.audit import VERSION, ZERO
from ..times import day_of, iso
from .account import Accounts
from .base import Deps, UseCase
from .errors import ServiceError
from .identity import Identity
from .scoring import Scoring, band

# FR-CL-8: reports kept per post; older ones give way.
MAX_REPORTS = 100


class Posts(UseCase):
    def __init__(self, deps: Deps, accounts: Accounts):
        super().__init__(deps)
        self.accounts = accounts

    def result(self, record: PostRecord, identity: Identity | None, own: VoteRecord | None) -> dict:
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
        result["reasons"] = Scoring.reasons(record.items, crowd, shown)
        result["crowd"] = Scoring.crowd_view(crowd, closed, own, identity)
        return result

    def own_vote(self, record: PostRecord, identity: Identity | None) -> VoteRecord | None:
        if identity is None or record.score is None:
            return None
        return self.store.get_vote(record.post["post_id"], identity.uid)

    def existing(self, post_id: str) -> PostRecord:
        record = self.store.get_post(post_id)
        if record is None:
            raise ServiceError("not_found", "No such post.")
        return record

    def get_post(self, post_id: str, identity: Identity | None) -> dict:
        record = self.existing(post_id)
        self.accounts.user_for(identity)
        return self.result(record, identity, self.own_vote(record, identity))

    def history(self, post_id: str) -> dict:
        record = self.existing(post_id)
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
                "explorer_url": self.explorer(e.get("tx_hash")),
            }
            for e in reversed(self.store.history_of(post_id))
        ]
        return {
            "post_id": post_id,
            "post_key": self.recorder.post_key(record.post["post_id"], record.k_post),
            "entries": entries,
        }

    def audit_day(self, day: str) -> dict:
        """GET /audit/{day}: the leaves the day added to the log, in the log's order, and the day's
        anchor (step four of the outsider's check).
        """
        anchor = self.store.get_day_anchor(day)
        if anchor is None:
            raise ServiceError("not_found", "No anchor for that day.")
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
            "explorer_url": self.explorer(anchor.get("tx_hash")),
        }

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

    # ------------------------------------------------------------------ feedback (FR-CL-7, FR-CL-8)

    def rate_explanation(self, post_id: str, helpful: bool) -> None:
        """Was this explanation helpful? Two counts per post, nothing about who answered."""

        def txn(tx: Transaction):
            record = tx.get_post(post_id)
            if record is None:
                raise ServiceError("not_found", "No such post.")
            record.helpful["helpful" if helpful else "not_helpful"] += 1
            tx.put_post(record)

        self.store.run(txn)

    def report_problem(self, post_id: str, problem: str, details: str) -> None:
        """Report a problem: kept with the post for the team (UC-14), MAX_REPORTS at most."""

        def txn(tx: Transaction):
            record = tx.get_post(post_id)
            if record is None:
                raise ServiceError("not_found", "No such post.")
            record.reports.append({"problem": problem, "details": details, "at": iso(self.now())})
            del record.reports[:-MAX_REPORTS]
            tx.put_post(record)

        self.store.run(txn)

    def explorer(self, tx_hash: str | None) -> str | None:
        return self.settings.chain_explorer + tx_hash if tx_hash else None

    # ------------------------------------------------------------------ scoring

    def apply_score(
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
        mix = self.pipeline.crowd.blend(unrounded, votes, self.settings.crowd_k)
        fc = record.fact_check or {}
        before = record.score["trust_index"] if record.score else None
        score = Scoring.compose(record.fact_check, mix)
        trust, blended = score["trust_index"], score["blended_index"]
        applies = score["basis"] == "fact_check"
        record.score = {
            **score,
            "updated_at": iso(now),
            "model_version": self.settings.model_version,
        }
        record.crowd = Scoring.crowd(mix, m, blended, record.real_votes, record.fake_votes)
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
        key = self.recorder.post_key(record.post["post_id"], record.k_post)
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
            tx.put_history_entry(self.recorder.close(last, key))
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
            self.recorder.close(entry, key)
        tx.put_history_entry(entry)
