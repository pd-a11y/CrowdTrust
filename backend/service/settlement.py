"""Settlement (figure 4.1, service layer): the fact-check snapshot a post stores (figure 4.3), and
the settling of a verdict's reputations inside the transaction that writes the verdict (4.2.2,
C.6, B.10).

A verdict settles once and only once (I7). When a verdict applies and the post has not settled it
yet, the transaction that writes the verdict also reads the post's votes, their accounts and the
author's record, writes each counted vote's result on the vote, raises the voters' and the
author's Beta counts, and writes the verdict's claim_hash on the post as `settled_fact_check`. A
rerun of the transaction is the same transaction; a second pass over the same verdict finds the
marker and settles nothing. Nothing about a settlement is written outside that transaction.

A correction (4.2.5, C.8) undoes a settled verdict that was matched to the wrong post: in one
transaction it writes a history entry of cause `correction`, puts the score back to the blended
index, takes back each vote's result (kept on the vote for this) and the author's counts, adds the
fact-check's claim to the post's excluded claims and keeps voting closed until the next Malaysian
day. An administrator runs it with a script (tools/correct_fact_check.py); no route calls it.
"""

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta

from ..adapters.store import AuthorRecord as StoredAuthor
from ..adapters.store import (
    HistoryEntry,
    PostRecord,
    Tombstone,
    Transaction,
    UserRecord,
    VoteRecord,
)
from ..metrics import Metrics
from ..pipeline.interfaces import Crowd, FactCheckResult
from ..pipeline.pipeline import nothing_found
from ..times import MALAYSIA, day_of, iso, stamp
from .base import Deps, UseCase
from .errors import ServiceError
from .posts import Posts, holds_result, leave_totals
from .scoring import verdict_applies

# The result kept on a vote (table 4.3: votes.settled), and the Beta count it raises.
RIGHT, WRONG = "right", "wrong"
COUNT_OF = {RIGHT: "r", WRONG: "s"}
# Once a verdict applies, the settlement the account reads of its own vote, by the result kept
# on it (4.1.6.8); None is a vote the verdict could not settle.
SETTLEMENT_OF = {RIGHT: "matched", WRONG: "missed", None: "not_counted"}


def fact_check_snapshot(
    result: FactCheckResult,
    recheck_until: str | None,
    now: datetime,
    excluded: list[str] | tuple[str, ...] = (),
) -> dict:
    """The post's `fact_check` (figure 4.3) from a completed search, or from a first check's
    failed lookup: the record's fields, and the two the service owns.

    `recheck_until` is the last day of the recheck period, set at the first check and kept by
    every recheck. `next_recheck_at` is this time tomorrow while no verdict applies, and None once
    one does (the contract: a recheck is planned only when no verdict was found). Only these keys
    are written, so nothing a module returns can add one or overwrite the service's two.

    `excluded` holds the post's excluded claims (4.2.5): a result about one of them was corrected
    on this post as a wrong match, so it is stored as a search that found nothing, and it never
    applies again. The module returns one result, its best match, so an excluded best match hides
    any other match of that day's search; the next day's recheck searches again.
    """
    if result.searched and result.claim_hash in excluded:
        result = nothing_found(result.last_searched_at)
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


def next_malaysian_day(now: datetime) -> str:
    """The Malaysian day after the one `now` falls in, YYYY-MM-DD: when a corrected post takes
    votes again (4.2.5, I5)."""
    return (date.fromisoformat(day_of(now)) + timedelta(days=1)).isoformat()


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


def how_settled(vote: VoteRecord, record: PostRecord) -> str:
    """How an account's own vote stands with a published fact-check (4.1.6.8), from what the
    vote and its post already hold; nothing is computed again and nothing is written.

    While no verdict applies, the post decides: `waiting` while it is in its recheck period,
    `no_fact_check` once it has left it (FR-FC-5). A fact-check that is only related, or whose
    rating is outside the table, is no verdict. Once one applies, the result kept on the vote
    decides: `matched` or `missed`, the two the account's counts are made of, or
    `not_counted` for a vote the verdict could not settle: cast on or after the fact-check's
    publication day, a verdict with no review date, a mixed rating (C.6). A correction clears
    the result and the verdict together (4.2.5), so the vote is then what the post makes it.
    """
    if not verdict_applies(record.fact_check):
        return "waiting" if record.recheck_active else "no_fact_check"
    return SETTLEMENT_OF[vote.settled]


@dataclass
class Reads:
    """What the settlement read in the verdict's transaction, before its first write: the post's
    votes, the account of each vote that has a uid (a record, a deletion's tombstone, or None when
    the account is gone), and the author's record (None when the post has no author or the author
    has none yet)."""

    votes: list[VoteRecord] = field(default_factory=list)
    accounts: dict[str, UserRecord | Tombstone | None] = field(default_factory=dict)
    author: StoredAuthor | None = None

    def votes_of_voided_accounts(self) -> list[VoteRecord]:
        """The votes whose account was voided (4.1.7): its record says when it was disabled."""
        return [vote for vote in self.votes if self._voided(vote.uid)]

    def _voided(self, uid: str | None) -> bool:
        account = self.accounts.get(uid) if uid else None
        return isinstance(account, UserRecord) and account.disabled_at is not None


class Settlement:
    """The settlement step of a verdict's transaction (4.2.2, B.10: `Crowd.settle` decides, the
    service only writes the results). Two methods, so that every read comes before the first
    write, as Firestore wants: `read` before the score and the history entry are written, `apply`
    after them. Holds the crowd module, so the first check and the recheck each make one, and the
    metrics a correction counts its odd cases with (`reverse`)."""

    def __init__(self, crowd: Crowd, metrics: Metrics | None = None):
        self.crowd = crowd
        self.metrics = metrics or Metrics()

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

    # ------------------------------------------------------------------ the reversal (4.2.5, C.8)

    def reverse(
        self,
        tx: Transaction,
        record: PostRecord,
        reads: Reads,
        mapped_score: int | None,
        dropped: frozenset[str] = frozenset(),
    ) -> tuple[int, bool]:
        """Takes back what the settlement of a verdict with `mapped_score` wrote: each vote's
        result and its account's count, and the author's counts. Writes through `tx`, after the
        caller's reads. `dropped` names the accounts whose vote the caller deletes in the same
        transaction. Returns how many votes were taken back and whether the author was."""
        votes_reversed = self._reverse_voters(tx, reads, dropped)
        verdict = self.crowd.verdict(mapped_score)
        if verdict is None:
            # A mixed rating moved no count (see `apply`).
            return votes_reversed, False
        return votes_reversed, self._reverse_author(tx, record, reads.author, verdict)

    def _reverse_voters(self, tx: Transaction, reads: Reads, dropped: frozenset[str]) -> int:
        """C.8: by the result kept on each vote (votes.settled), its account's `r` (right) or `s`
        (wrong) goes down by one, and the vote's result is cleared. A vote without a uid keeps its
        result: its account no longer exists and its key is random. An account that is gone, or
        a deletion's tombstone, has no count to take back. A vote of a `dropped` account is not
        written again, since the caller deletes it; its account's count is taken back all the
        same."""
        votes = [v for v in reads.votes if v.uid and v.settled is not None]
        for vote in votes:
            count = COUNT_OF[vote.settled]
            if vote.uid not in dropped:
                vote.settled = None
                tx.put_vote(vote)
            account = reads.accounts.get(vote.uid)
            if isinstance(account, UserRecord):
                setattr(account, count, self._less(getattr(account, count), 1, "voter"))
                tx.put_user(account)
        return len(votes)

    def _reverse_author(
        self, tx: Transaction, record: PostRecord, author: StoredAuthor | None, verdict: str
    ) -> bool:
        """FR-CR-4 undone: the author's counts lose what the verdict added. The crowd module says
        what one verdict adds (author_after from zero counts); the service only subtracts it. `r`
        and `s` follow the counts, as in the settlement. A post without an author, an author
        without a record and a removed author (NFR-PR-4) are left alone."""
        if not record.post.get("author_handle") or author is None or author.removed:
            return False
        added_true, added_false = self.crowd.author_after(0, 0, verdict)
        author.true_count = self._less(author.true_count, added_true, "author")
        author.false_count = self._less(author.false_count, added_false, "author")
        author.r, author.s = author.true_count, author.false_count
        tx.put_author(author)
        return True

    def _less(self, count: int, amount: int, whose: str) -> int:
        """`count` minus `amount`, never below 0. A count that would go below 0 was not raised by
        this verdict (a hand edit, say): it is left at 0, and the event is counted so the team
        can look."""
        if count < amount:
            self.metrics.event("correction_count_below_zero", whose=whose)
            return 0
        return count - amount


class Rehearsal:
    """A transaction that reads as `tx` does and drops every write, so a correction or a voiding
    can be shown before it is run (tools/correct_fact_check.py and tools/void_accounts.py without
    --yes): the same code runs, and nothing is written. It offers only the reads and writes those
    two make."""

    def __init__(self, tx: Transaction):
        self.tx = tx

    def get_post(self, post_id: str) -> PostRecord | None:
        return self.tx.get_post(post_id)

    def get_vote(self, post_id: str, uid: str) -> VoteRecord | None:
        return self.tx.get_vote(post_id, uid)

    def get_entry(self, post_id: str, seq: int) -> HistoryEntry | None:
        return self.tx.get_entry(post_id, seq)

    def votes_of_post(self, post_id: str) -> list[VoteRecord]:
        return self.tx.votes_of_post(post_id)

    def get_user(self, uid: str) -> UserRecord | Tombstone | None:
        return self.tx.get_user(uid)

    def get_author(self, handle: str) -> StoredAuthor | None:
        return self.tx.get_author(handle)

    def put_post(self, record: PostRecord) -> None:
        pass

    def put_entry(self, entry: HistoryEntry) -> None:
        pass

    def append_history(self, entry: HistoryEntry) -> None:
        pass

    def put_vote(self, vote: VoteRecord) -> None:
        pass

    def delete_vote(self, post_id: str, uid: str) -> None:
        pass

    def put_user(self, user: UserRecord) -> None:
        pass

    def put_author(self, author: StoredAuthor) -> None:
        pass


class Corrections(UseCase):
    """docs/runbook.md, section 6 (4.2.5): an administrator, after checking a report, undoes a
    fact-check that was matched to the wrong post. It runs under no lease: it is not a job, and
    one transaction is enough for a vote or a recheck on the same post to come before or after
    it, never in between (4.1.8)."""

    def __init__(self, deps: Deps, posts: Posts):
        super().__init__(deps)
        self.posts = posts
        self.settlement = Settlement(self.pipeline.crowd, self.metrics)

    def correct(self, post_id: str) -> dict:
        """Runs the correction in one transaction and returns what it did."""
        return self.store.transaction(lambda tx: self._correct(tx, post_id))

    def preview(self, post_id: str) -> dict:
        """What `correct` would do now, from the same code, writing nothing."""
        return self.store.transaction(lambda tx: self._correct(Rehearsal(tx), post_id))

    def _correct(self, tx: Transaction, post_id: str) -> dict:
        """The correction's transaction (4.2.5, C.8, 4.1.8), every read before the first write.

        Reads: the post, its tail entry, its votes, the account of each vote that has one, and
        the author's record. Then: the fact-check becomes nothing found and its claim is
        excluded; the votes of voided accounts leave the totals; the score is blended again and
        a `correction` entry written, after the open votes entry is closed; each vote's result
        and the author's counts are taken back; the settlement marker is cleared and voting
        stays closed until the next Malaysian day.
        """
        record = tx.get_post(post_id)
        self._refuse_unless_settled(record)
        last = tx.get_entry(post_id, record.history_seq)
        reads = self._read_settled(tx, record)
        voided = reads.votes_of_voided_accounts()
        now = self.now()
        old, before = record.fact_check, record.score["trust_index"]

        record.excluded_claims = [*record.excluded_claims, old["claim_hash"]]
        # Not a new search: the last one's time stays, and the recheck goes on tomorrow.
        record.fact_check = fact_check_snapshot(
            nothing_found(old["last_searched_at"]), old["recheck_until"], now
        )
        # Voting stays closed for the rest of this Malaysian day (I5): see posts.voting_held.
        record.voting_reopens_on = next_malaysian_day(now)
        self._drop(tx, record, voided)
        self.posts.apply_score(tx, record, "correction", last)
        votes_reversed, author_reversed = self.settlement.reverse(
            tx, record, reads, old["mapped_score"], frozenset(vote.uid for vote in voided)
        )
        record.settled_fact_check = None
        tx.put_post(record)
        return {
            "post_id": post_id,
            "verdict": {
                "claim_text": old["claim_text"],
                "rating_text": old["rating_text"],
                "publisher": old["publisher"],
                "review_url": old["review_url"],
            },
            "before": before,
            "after": record.score["trust_index"],
            "votes_reversed": votes_reversed,
            "votes_voided": len(voided),
            "author_reversed": author_reversed,
            "voting_reopens_on": record.voting_reopens_on,
        }

    @staticmethod
    def _drop(tx: Transaction, record: PostRecord, voided: list[VoteRecord]) -> None:
        """4.1.7: voiding leaves an account's vote on a post whose verdict is published, because
        that post's score comes from the fact-check. The correction puts the score back to the
        blend of the votes, so such a vote leaves the totals here, before the score is blended
        again, and is deleted: a voided account's vote never counts again."""
        for vote in voided:
            leave_totals(record, vote)
            tx.delete_vote(vote.post_id, vote.uid)

    @staticmethod
    def _refuse_unless_settled(record: PostRecord | None) -> None:
        """Only a verdict this version settled is corrected; anything else is refused before any
        write: no post or no result, a score not based on a fact-check, or a verdict whose
        settlement marker is not on the post."""
        if not holds_result(record) or record.score is None:
            raise ServiceError("not_found", "No such post.")
        if record.score["basis"] != "fact_check":
            raise ServiceError("not_found", "No fact-check applies to this post.")
        settled = record.settled_fact_check
        if settled is None or settled != record.fact_check["claim_hash"]:
            raise ServiceError("not_found", "The post's verdict was not settled by this service.")

    @staticmethod
    def _read_settled(tx: Transaction, record: PostRecord) -> Reads:
        """What the correction changes: the post's votes, the account of each vote that has one
        (its count is taken back if the vote holds a result, and a voided account's vote is
        dropped), and the author's record."""
        reads = Reads(votes=tx.votes_of_post(record.post["post_id"]))
        reads.accounts = {v.uid: tx.get_user(v.uid) for v in reads.votes if v.uid}
        handle = record.post.get("author_handle")
        if handle:
            reads.author = tx.get_author(handle)
        return reads
