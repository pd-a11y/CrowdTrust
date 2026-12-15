"""Posts and history (figure 4.1, service layer): the stored result as a viewer sees it, the
append-only history and the day's audit, feedback and reports, and the scoring transaction step
that every change of a score goes through."""

from datetime import datetime, timedelta

from ..adapters.store import (
    STORE_ONLY,
    FeedbackRecord,
    HistoryEntry,
    PostRecord,
    ReportRecord,
    Transaction,
    VoteRecord,
)
from ..pipeline.audit import VERSION, ZERO
from ..times import day_of, iso, stamp
from .base import UseCase
from .errors import ServiceError
from .identity import Identity
from .scoring import Scoring, band

# Table 4.4: a report is kept for 30 days after it was first sent.
REPORT_KEEP_DAYS = 30


def holds_result(record: PostRecord | None) -> bool:
    """Whether a post's document holds a result. The document is made when the post's first check
    registers (4.2.2, C.6) and has a gate only once a check closed with a result, a score or a gate
    that stopped the check; until then the post does not exist for any reader."""
    return record is not None and record.gate is not None


def leave_totals(record: PostRecord, vote: VoteRecord) -> None:
    """A vote's weight and its count leave the post's totals (4.1.4). The caller blends the score
    again and deletes the vote, in the same transaction."""
    if vote.choice == "real":
        record.real_weight -= vote.weight
        record.real_votes -= 1
    else:
        record.fake_weight -= vote.weight
        record.fake_votes -= 1


def voting_held(record: PostRecord, today: str) -> bool:
    """Whether a correction holds the post's voting closed on the Malaysian day `today` (4.2.5,
    I5): its transaction closed that day's votes entry, so a vote the same day would open a
    second votes entry for the day. From `voting_reopens_on` on, the post is as any open post,
    with nothing to write: the day alone decides."""
    return record.voting_reopens_on is not None and today < record.voting_reopens_on


def as_returned(name: str, part: dict | None) -> dict | None:
    """An object of a post's document as the API returns it: without the fields only the store
    keeps (STORE_ONLY), such as the fact-check's claim_hash."""
    if part is None:
        return None
    hidden = STORE_ONLY.get(name, set())
    return {key: value for key, value in part.items() if key not in hidden}


def fact_check_returned(record: PostRecord) -> dict | None:
    """The post's fact-check as the API returns it. A search that finds no verdict notes the
    next one a day later, the last search of the recheck period too, and no run takes that one
    up: the post has left the period (`recheck_active`), so no next recheck is returned and a
    client can say that the rechecks have ended (FR-FC-5)."""
    returned = as_returned("fact_check", record.fact_check)
    if returned is not None and not record.recheck_active:
        returned["next_recheck_at"] = None
    return returned


class Posts(UseCase):
    def result(self, record: PostRecord, identity: Identity | None, own: VoteRecord | None) -> dict:
        result = {
            "post": record.post,
            "gate": record.gate,
            "score": record.score,
            "reasons": None,
            "machine": record.machine,
            "fact_check": fact_check_returned(record),
            "crowd": None,
        }
        if record.score is None:
            return result
        crowd = record.crowd
        closed = record.score["basis"] == "fact_check"
        shown = own is not None or closed
        held = voting_held(record, day_of(self.now()))
        reopens_on = record.voting_reopens_on if held else None
        result["reasons"] = Scoring.reasons(record.items, crowd, shown)
        result["crowd"] = Scoring.crowd_view(crowd, closed, own, identity, reopens_on)
        return result

    def own_vote(self, record: PostRecord, identity: Identity | None) -> VoteRecord | None:
        if identity is None or record.score is None:
            return None
        return self.store.get_vote(record.post["post_id"], identity.uid)

    def existing(self, post_id: str) -> PostRecord:
        record = self.store.get_post(post_id)
        if not holds_result(record):
            raise ServiceError("not_found", "No such post.")
        return record

    def get_post(self, post_id: str, identity: Identity | None) -> dict:
        record = self.existing(post_id)
        return self.result(record, identity, self.own_vote(record, identity))

    def history(self, post_id: str) -> dict:
        """GET /posts/{post_id}/history: the entries, newest first, and the pseudonym they carry,
        the one stored in the post document when it was first created (4.1.8.5, 4.1.8.6). It does
        not change while the document lives, so a post the gate stopped, with no entry yet, already
        shows the pseudonym its first entry will take. Each entry gives the params_version it was
        stored with, beside its canonical form (4.1.4.7)."""
        record = self.existing(post_id)
        stored = self.store.entries_of(post_id)
        entries = [
            {
                "v": VERSION,
                "seq": e.seq,
                "at": e.at,
                "day": e.day,
                "before": e.before,
                "after": e.after,
                "cause": e.cause,
                "machine": e.machine,
                "prev_hash": e.prev_hash,
                "entry_hash": e.entry_hash,
                # An entry still open shows as pending; the contract has no third value (C.1).
                "chain_status": "pending" if e.chain_status == "open" else e.chain_status,
                "recorded_at": e.recorded_at,
                "tx_hash": e.tx_hash,
                "explorer_url": self.explorer(e.tx_hash),
                "params_version": e.params_version,
            }
            for e in reversed(stored)
        ]
        return {"post_id": post_id, "post_key": record.post_key, "entries": entries}

    def audit_day(self, day: str) -> dict:
        """GET /audit/{day}: the day's leaves, the closed entries whose day it is in (post_key,
        seq) order, and the day's anchor, the number and root of their tree (step four of the
        outsider's check, 4.1.8.2; one tree a day, figure 4.13). `leaves_before` stays in the
        contract's v1, which only adds fields (4.1.3.8), and is always 0: no day's tree holds
        another day's leaves.

        The leaf of a removed post's entry is its tombstone's hash, marked erased, without its
        pseudonym: no route returns a removed post's post_key any more (UC-12), and the outsider
        checks such a leaf by its place in the day's list alone (4.1.8, C.3).
        """
        anchor = self.store.get_anchor(day)
        if anchor is None:
            raise ServiceError("not_found", "No anchor for that day.")
        leaves = []
        for entry in self.store.history_closed_on(day):
            # A tombstone (ErasedEntry) has `erased`; an entry has no such field.
            erased = getattr(entry, "erased", False)
            leaves.append(
                {
                    "post_key": None if erased else entry.post_key,
                    "seq": entry.seq,
                    "entry_hash": entry.entry_hash,
                    "erased": erased,
                }
            )
        return {
            "day": day,
            "leaves_before": 0,
            "entry_count": anchor.entry_count,
            "leaves": leaves,
            "merkle_root": anchor.merkle_root,
            "chain_status": "on_chain" if anchor.recorded_at else "pending",
            "recorded_at": anchor.recorded_at,
            "tx_hash": anchor.tx_hash,
            "explorer_url": self.explorer(anchor.tx_hash),
        }

    def needs_votes(self, limit: int) -> dict:
        """FR-OP-2: uncertain posts with few votes, fewest first, no published verdict. A post
        whose voting a correction holds until the next Malaysian day (4.2.5) is left out for that
        day: it takes no votes yet."""
        today = day_of(self.now())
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
                if not voting_held(r, today)
            ]
        }

    # ------------------------------------------------------------------ feedback (FR-CL-7, FR-CL-8)

    def rate_explanation(self, post_id: str, helpful: bool, identity: Identity | None) -> None:
        """Was this explanation helpful? Stored only while the study switch is on, and only for a
        participant: one answer per post and participant number, replaced by a later one, never
        under the account (FR-CL-7, 4.1.6, C.1). Anything else writes nothing, and the caller is
        answered the same way."""
        self.existing(post_id)
        if not self.settings.study or identity is None or identity.participant is None:
            return
        self.store.put_feedback(
            FeedbackRecord(post_id, identity.participant, helpful, iso(self.now()))
        )

    def report_problem(self, post_id: str, option: str, note: str) -> None:
        """Report a problem, kept for the team (UC-14) with no account or IP: one document per post
        and report, whose count a repeat raises; it expires 30 days after the first one (table 4.3,
        table 4.4, C.1)."""
        now = self.now()

        def txn(tx: Transaction):
            if not holds_result(tx.get_post(post_id)):
                raise ServiceError("not_found", "No such post.")
            report = tx.get_report(post_id, option, note)
            if report is None:
                expires = stamp(now + timedelta(days=REPORT_KEEP_DAYS))
                report = ReportRecord(post_id, option, note, 0, iso(now), expires)
            report.count += 1
            tx.put_report(report)

        self.store.transaction(txn)

    def problem_reports(self, option: str | None = None, since: str | None = None) -> list[dict]:
        """The stored reports of a problem for the person on call (4.2.5, UC-14), newest first,
        each with its post, option, note, count and the Malaysian day it was first sent; only
        those with `option`, and only those sent on or after the day `since`, when given. It reads
        the whole collection, which a report leaves after 30 days, and writes nothing."""
        found = []
        for report in self.store.all_reports():
            sent = datetime.fromisoformat(report.created_at.replace("Z", "+00:00"))
            if option is not None and report.option != option:
                continue
            if since is not None and day_of(sent) < since:
                continue
            found.append((sent, report))
        found.sort(key=lambda pair: (pair[0], pair[1].post_id), reverse=True)
        return [
            {
                "day": day_of(sent),
                "post_id": report.post_id,
                "option": report.option,
                "note": report.note,
                "count": report.count,
            }
            for sent, report in found
        ]

    def explorer(self, tx_hash: str | None) -> str | None:
        return self.settings.chain_explorer + tx_hash if tx_hash else None

    # ------------------------------------------------------------------ scoring

    def apply_score(
        self, tx: Transaction, record: PostRecord, cause: str, last: HistoryEntry | None = None
    ) -> None:
        """Blends M with the vote totals (F6), keeps the derived query fields, and logs a change in
        the history (FR-HS-1), through `tx`.

        `last` is the post's latest history entry, read by the caller before any write: a change
        from votes on the same Malaysian day accumulates on it (FR-HS-2).

        M and the blended index are each rounded once, half up, and the crowd's item is the
        difference of the two (B.9): the blend starts from M unrounded.

        A new entry takes the post's pseudonym from the post document (C.8), and an entry closed
        here is hashed under the pseudonym it carries. Every entry written, and the open votes
        entry at each vote merged into it, keeps the version of the parameters in force
        (4.1.4.7), so the history still matches the blend made at the time.
        """
        now = self.now()
        m = record.machine["m"]
        unrounded = m if record.m_unrounded is None else record.m_unrounded
        # The totals are whole thousandths (4.1.5); the crowd module takes the weights themselves.
        votes = [
            (weight / 1000, choice)
            for weight, choice in ((record.real_weight, "real"), (record.fake_weight, "fake"))
            if weight > 0
        ]
        mix = self.pipeline.crowd.blend(unrounded, votes, self.settings.crowd_k)
        fc = record.fact_check or {}
        before = record.score["trust_index"] if record.score else None
        score = Scoring.compose(record.fact_check, mix)
        trust, blended = score["trust_index"], score["blended_index"]
        applies = score["basis"] == "fact_check"
        # 4.1.4: a result keeps the model that computed its M. Only a first check runs the model; a
        # vote or a recheck blends again, with the parameters in force now.
        scored_now = cause == "first_check" or record.score is None
        record.score = {
            **score,
            "updated_at": iso(now),
            "model_version": (
                self.settings.model_version if scored_now else record.score["model_version"]
            ),
            "params_version": self.settings.params_version,
        }
        record.crowd = Scoring.crowd(
            mix,
            m,
            blended,
            record.real_votes,
            record.fake_votes,
            record.real_weight,
            record.fake_weight,
        )
        # A verdict closes voting. The one day a correction holds it closed (4.2.5) is not
        # stored here: `voting_held` decides it from the day when a vote arrives, an account is
        # deleted, a result is shown or the needs-votes list is read, so nothing has to open the
        # post again the next day.
        record.voting_open = not applies
        # 4.1.3: pasted text, and a page text checked as one, may hold a third party's personal
        # data, so only a post read from X is ever listed as needing votes.
        read_from_x = record.post["source"] == "x"
        record.needs_votes = read_from_x and not applies and band(trust) == "uncertain"
        record.has_votes = record.real_votes + record.fake_votes > 0
        today = day_of(now)
        record.recheck_active = (
            bool(fc) and not applies and (fc.get("recheck_until") or "") >= today
        )
        # Due on the day of next_recheck_at, the next day, whether the lookup found nothing or
        # failed (table 4.9: a failed lookup is tried again the next day, not at the next run).
        if not record.recheck_active:
            record.recheck_due = None
        elif not fc.get("next_recheck_at"):
            record.recheck_due = today
        else:
            due = datetime.fromisoformat(fc["next_recheck_at"].replace("Z", "+00:00"))
            record.recheck_due = day_of(due)
        is_open = last is not None and last.entry_hash is None
        if cause == "votes" and is_open and last.cause == "votes" and last.day == today:
            # The day's votes accumulate on one open entry (FR-HS-2), also when the rounded index
            # stays where it was: table 4.7, its time is the day's last vote and its totals are
            # the totals at that time, and its parameters are the ones that vote was blended with.
            last.after, last.at, last.machine = trust, iso(now), m
            last.real_votes, last.fake_votes = record.real_votes, record.fake_votes
            last.params_version = self.settings.params_version
            tx.put_entry(last)
            return
        # A first score and a correction always add their entry; a correction's history has one
        # more entry even when the index does not move (4.2.5).
        if before == trust and cause not in ("first_check", "correction"):
            if is_open and applies:
                # A verdict that applies closes the open votes entry in its own transaction even
                # when the index stays where it was (4.1.4, 4.1.8: voting closes with it); no
                # entry is added. A recheck that found no verdict leaves the entry open: the
                # day's later votes still land on it.
                tx.put_entry(self.recorder.close(last))
            return
        if is_open:
            # Superseded: the open votes entry closes now, with its hash, and never changes again.
            tx.put_entry(self.recorder.close(last))
        record.history_seq += 1
        entry = HistoryEntry(
            post_id=record.post["post_id"],
            seq=record.history_seq,
            v=VERSION,
            post_key=record.post_key,
            at=iso(now),
            day=today,
            before=before,
            after=trust,
            cause=cause,
            machine=m,
            real_votes=record.real_votes,
            fake_votes=record.fake_votes,
            prev_hash=last.entry_hash if last else ZERO,
            # Open until it is closed with its hash (table 4.3, C.1).
            chain_status="open",
            params_version=self.settings.params_version,
        )
        if cause != "votes":
            # First scores and verdicts close as they are written (4.1.4); votes close at day's end.
            self.recorder.close(entry)
        tx.append_history(entry)
