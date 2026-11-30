"""Voiding a group of accounts (system design 4.1.7, the recovery layer; appendix C.2; table 4.3,
`disabled_at`; 4.2.5, the runbook's item on voiding).

After checking the daily report of suspicious votes, the person on call voids a group of
accounts with tools/void_accounts.py; no route reaches it. For each account, in this order:

1. The account is disabled: `disabled_at` is written on its record, in a transaction that reads
   the record and writes it back, and an account disabled already keeps its time. The vote reads
   the record, so from then on the account's votes are refused as unauthorized, even with a token
   that has not expired (C.2). The design writes the disabling after the votes are withdrawn;
   done in that order, a vote cast between the two steps would stay counted, so the account is
   disabled first, as a deletion writes its tombstone first. The end state is the same.
2. Its votes are released, one transaction per vote, the per-vote transaction of an account's
   deletion (4.1.7) with one difference. On an open post the vote leaves the totals, the score is
   blended again and the change goes into the day's votes entry (`Accounts.withdraw`). On a post
   whose verdict is published the vote is left as it is: the score comes from the fact-check
   and is not affected (4.1.7), and the account still exists, so nothing is anonymised; if
   that verdict is corrected later, the correction drops the vote before it blends the score
   again (`Corrections` in settlement.py), so a voided account's vote never counts again. On a
   post a correction pauses for the day the vote is left as well, so that no second votes entry
   opens that day (I5); running the voiding again the next day releases it.

The account keeps its record: its email and its `r` and `s` stay. History is append-only, so no
earlier entry changes. A run that stops half-way is run again and does only what is left: a
released vote is gone from the account's votes, and the disabling keeps its first time.

Before anything is written, every account of the call is read: an account with no record
refuses the whole call (not_found), and a deleted one (a tombstone) is reported and skipped. The
preview runs the same code on a transaction that drops every write (`Rehearsal`).
"""

from dataclasses import asdict, dataclass

from ..adapters.store import Tombstone, Transaction, UserRecord
from ..times import day_of, iso
from .account import Accounts
from .base import Deps, UseCase
from .errors import ServiceError
from .posts import Posts, voting_held
from .settlement import Rehearsal

# What happened to one vote of a voided account.
RELEASED, LEFT_CLOSED, LEFT_PAUSED = "released", "left_closed", "left_paused"


@dataclass
class VoidedAccount:
    """One account of the call: `voided`, or `deleted` when its record is a tombstone; when it
    was disabled; and its votes released, left on closed posts and left on paused posts (to be
    released by running the voiding again the next day)."""

    uid: str
    status: str
    disabled_at: str | None = None
    released: int = 0
    left_closed: int = 0
    left_paused: int = 0


class Voiding(UseCase):
    def __init__(self, deps: Deps, posts: Posts, accounts: Accounts):
        super().__init__(deps)
        self.posts = posts
        self.accounts = accounts

    def void(self, uids: list[str]) -> dict:
        """Voids the accounts and returns what was done; one `accounts_voided` event, with the
        number of accounts voided and of votes released, and no uid."""
        summary = self._run(uids, rehearse=False)
        self.metrics.event(
            "accounts_voided",
            accounts=summary["accounts_voided"],
            votes_released=summary["votes_released"],
        )
        return summary

    def preview(self, uids: list[str]) -> dict:
        """What `void` would do now, from the same code, writing nothing."""
        return self._run(uids, rehearse=True)

    # ------------------------------------------------------------------ the steps

    def _run(self, uids: list[str], rehearse: bool) -> dict:
        uids = list(dict.fromkeys(uids))
        if not uids:
            raise ServiceError("invalid_request", "Name at least one account.")
        records = self._read_all(uids)
        done = [self._void_account(uid, records[uid], rehearse) for uid in uids]
        return self._summary(done)

    def _read_all(self, uids: list[str]) -> dict:
        """Every account of the call, read before the first write: one without a record refuses
        the call, so nothing is written for any of them."""
        records = {uid: self.store.get_user(uid) for uid in uids}
        missing = [uid for uid, record in records.items() if record is None]
        if missing:
            raise ServiceError("not_found", f"No account: {', '.join(missing)}.")
        return records

    def _void_account(self, uid: str, record, rehearse: bool) -> VoidedAccount:
        """Disabled first, then each vote released in its own transaction."""
        if isinstance(record, Tombstone):
            return VoidedAccount(uid, "deleted")
        disabled_at = self._transaction(lambda tx: self._disable(tx, uid), rehearse)
        if disabled_at is None:
            # Deleted since it was read: a deletion releases its votes itself.
            return VoidedAccount(uid, "deleted")
        voided = VoidedAccount(uid, "voided", disabled_at)
        for own in self.store.votes_of(uid):

            def txn(tx: Transaction, post_id: str = own.post_id) -> str | None:
                return self._void_vote(tx, post_id, uid)

            outcome = self._transaction(txn, rehearse)
            if outcome is not None:
                setattr(voided, outcome, getattr(voided, outcome) + 1)
        return voided

    def _transaction(self, fn, rehearse: bool):
        """One transaction of the store; in a preview, its writes are dropped."""
        if rehearse:
            return self.store.transaction(lambda tx: fn(Rehearsal(tx)))
        return self.store.transaction(fn)

    def _disable(self, tx: Transaction, uid: str) -> str | None:
        """Writes `disabled_at` on the account's record unless it is there already, and returns
        it; None, writing nothing, when the record is a tombstone or gone."""
        user = tx.get_user(uid)
        if not isinstance(user, UserRecord):
            return None
        if user.disabled_at is None:
            user.disabled_at = iso(self.now())
            tx.put_user(user)
        return user.disabled_at

    def _void_vote(self, tx: Transaction, post_id: str, uid: str) -> str | None:
        """One vote, with the three reads of a deletion's (the vote, the post, the post's latest
        entry) before any write. None when the vote is gone (an earlier run released it)."""
        vote = tx.get_vote(post_id, uid)
        if vote is None:
            return None
        record = tx.get_post(post_id)
        last = tx.get_entry(post_id, record.history_seq) if record and record.history_seq else None
        if record is None or record.score is None:
            tx.delete_vote(post_id, uid)
            return RELEASED
        if record.score["basis"] == "fact_check":
            return LEFT_CLOSED
        if voting_held(record, day_of(self.now())):
            return LEFT_PAUSED
        self.accounts.withdraw(tx, record, vote, last)
        return RELEASED

    @staticmethod
    def _summary(done: list[VoidedAccount]) -> dict:
        voided = [account for account in done if account.status == "voided"]
        return {
            "accounts": [asdict(account) for account in done],
            "accounts_voided": len(voided),
            "accounts_deleted": len(done) - len(voided),
            "votes_released": sum(account.released for account in voided),
            "votes_left_closed": sum(account.left_closed for account in voided),
            "votes_left_paused": sum(account.left_paused for account in voided),
        }
