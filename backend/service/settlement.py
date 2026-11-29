"""Settlement (figure 4.1, service layer): the fact-check snapshot a post stores (figure 4.3), and
the settling of a verdict's reputations inside the transaction that writes the verdict (4.2.2,
C.6, B.10).

A verdict settles once and only once (I7). When a verdict applies and the post has not settled it
yet, the transaction that writes the verdict also reads the post's votes, their accounts and the
author's record, writes each counted vote's result on the vote, raises the voters' and the
author's Beta counts, and writes the verdict's claim_hash on the post as `settled_fact_check`. A
rerun of the transaction is the same transaction; a second pass over the same verdict finds the
marker and settles nothing. Nothing about a settlement is written outside that transaction.
"""

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta

from ..adapters.store import AuthorRecord as StoredAuthor
from ..adapters.store import PostRecord, Tombstone, Transaction, UserRecord, VoteRecord
from ..pipeline.interfaces import Crowd, FactCheckResult
from ..times import MALAYSIA, iso, stamp
from .scoring import verdict_applies

# The result kept on a vote (table 4.3: votes.settled), and the Beta count it raises.
RIGHT, WRONG = "right", "wrong"
COUNT_OF = {RIGHT: "r", WRONG: "s"}


def fact_check_snapshot(result: FactCheckResult, recheck_until: str | None, now: datetime) -> dict:
    """The post's `fact_check` (figure 4.3) from a completed search, or from a first check's
    failed lookup: the record's fields, and the two the service owns.

    `recheck_until` is the last day of the recheck period, set at the first check and kept by
    every recheck. `next_recheck_at` is this time tomorrow while no verdict applies, and None once
    one does (the contract: a recheck is planned only when no verdict was found). Only these keys
    are written, so nothing a module returns can add one or overwrite the service's two.
    """
    snapshot = asdict(result)
    snapshot["next_recheck_at"] = None if verdict_applies(snapshot) else tomorrow(now)
    snapshot["recheck_until"] = recheck_until
    return snapshot


def postponed_snapshot(stored: dict, now: datetime) -> dict:
    """The snapshot of a recheck whose lookup failed (table 4.9): not a new search, so what the
    last lookup found stays exactly as it was, and only the next recheck moves to tomorrow."""
    return {**stored, "next_recheck_at": tomorrow(now)}


def tomorrow(now: datetime) -> str:
    """This time tomorrow: when a post without a verdict is searched again (table 4.9)."""
    return iso(now + timedelta(days=1))


def published_at(review_date: str) -> str:
    """The moment the fact-check's publication day begins in Malaysia, as a stamp (C.6): a vote
    cast at that moment or later is not counted, so a date-only review date leaves that day's
    votes out; the system's days are Malaysian (4.1.4). Stamps have a fixed six-digit fraction,
    so the crowd module can compare them as strings."""
    start = datetime.combine(date.fromisoformat(review_date), time(), MALAYSIA)
    return stamp(start)


def cast_stamp(cast_at: str) -> str:
    """A vote's `cast_at` as a stamp, comparable as a string with `published_at`."""
    return stamp(datetime.fromisoformat(cast_at.replace("Z", "+00:00")))


@dataclass
class Reads:
    """What the settlement read in the verdict's transaction, before its first write: the post's
    votes, the account of each vote that has a uid (a record, a deletion's tombstone, or None when
    the account is gone), and the author's record (None when the post has no author or the author
    has none yet)."""

    votes: list[VoteRecord] = field(default_factory=list)
    accounts: dict[str, UserRecord | Tombstone | None] = field(default_factory=dict)
    author: StoredAuthor | None = None


class Settlement:
    """The settlement step of a verdict's transaction (4.2.2, B.10: `Crowd.settle` decides, the
    service only writes the results). Two methods, so that every read comes before the first
    write, as Firestore wants: `read` before the score and the history entry are written, `apply`
    after them. Holds only the crowd module, so the first check and the recheck each make one."""

    def __init__(self, crowd: Crowd):
        self.crowd = crowd

    def read(self, tx: Transaction, record: PostRecord) -> Reads | None:
        """None when there is nothing to settle: no verdict applies, or the post has settled this
        verdict already (its `settled_fact_check` is the snapshot's claim_hash). Otherwise reads,
        in this order, what the settlement will change: the post's votes, the account of each
        vote with a uid, and the author's record. Nothing is read that `apply` will not use: no
        vote of a post whose totals hold none (a new post), no vote for a mixed rating or a
        verdict without a review date, and no author for a mixed rating or a post without one.
        """
        fc = record.fact_check
        if not verdict_applies(fc) or record.settled_fact_check == fc["claim_hash"]:
            return None
        reads = Reads()
        if self.crowd.verdict(fc["mapped_score"]) is None:
            # A mixed rating moves no count; the post is only marked.
            return reads
        if fc["review_date"] and record.real_votes + record.fake_votes > 0:
            reads.votes = tx.votes_of_post(record.post["post_id"])
            reads.accounts = {v.uid: tx.get_user(v.uid) for v in reads.votes if v.uid}
        handle = record.post.get("author_handle")
        if handle:
            reads.author = tx.get_author(handle)
        return reads

    def apply(self, tx: Transaction, record: PostRecord, reads: Reads) -> None:
        """The settlement's writes, after the score and the history entry: each counted vote's
        result and its account's count, the author's counts, and the marker on the post, which the
        caller writes with the post. A mixed rating (no verdict) moves no count and is marked too,
        so it is never read again."""
        fc = record.fact_check
        verdict = self.crowd.verdict(fc["mapped_score"])
        if verdict is not None:
            if fc["review_date"]:
                # C.6: without a review date the voters are not settled, the author is.
                self._settle_voters(tx, reads, verdict, published_at(fc["review_date"]))
            self._settle_author(tx, record, reads.author, verdict)
        record.settled_fact_check = fc["claim_hash"]

    def _settle_voters(self, tx: Transaction, reads: Reads, verdict: str, published: str) -> None:
        """FR-CR-5: the crowd module splits the votes cast before the publication day into right
        and wrong; each such vote keeps its result, and its account's `r` or `s` goes up by one.
        A vote without a uid is never rewritten (its key is random), and one already settled is
        not settled again (I7). An account that is gone or is a deletion's tombstone has no count
        to raise; its vote still gets its result."""
        votes = [v for v in reads.votes if v.uid and v.settled is None]
        right, wrong = self.crowd.settle(
            [(v.uid, v.choice, cast_stamp(v.cast_at)) for v in votes], verdict, published
        )
        results = {**dict.fromkeys(right, RIGHT), **dict.fromkeys(wrong, WRONG)}
        for vote in votes:
            result = results.get(vote.uid)
            if result is None:
                continue  # cast on or after the publication day: not counted
            vote.settled = result
            tx.put_vote(vote)
            account = reads.accounts.get(vote.uid)
            if isinstance(account, UserRecord):
                count = COUNT_OF[result]
                setattr(account, count, getattr(account, count) + 1)
                tx.put_user(account)

    def _settle_author(
        self, tx: Transaction, record: PostRecord, author: StoredAuthor | None, verdict: str
    ) -> None:
        """FR-CR-4: the author's counts take the verdict (crowd.author_after), and `r` and `s`
        equal them. An author with no record gets one; a removed author (NFR-PR-4) is not
        updated."""
        handle = record.post.get("author_handle")
        if not handle:
            return
        current = author or StoredAuthor(handle)
        if current.removed:
            return
        true_count, false_count = self.crowd.author_after(
            current.true_count, current.false_count, verdict
        )
        current.true_count, current.false_count = true_count, false_count
        current.r, current.s = true_count, false_count
        tx.put_author(current)
