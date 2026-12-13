"""Account (figure 4.1, service layer: consent, me, delete): the account's record, made when the
account agrees to the privacy notice (4.1.7), GET /me and DELETE /me; the account's votes are
listed by Votes (vote.py)."""

import time
from dataclasses import replace
from datetime import timedelta

from ..adapters.store import (
    HistoryEntry,
    PostRecord,
    Tombstone,
    Transaction,
    UserRecord,
    VoteRecord,
)
from ..metrics import record_call
from ..times import day_of, iso, stamp
from .base import Deps, UseCase
from .errors import ServiceError
from .identity import Identity
from .posts import Posts, leave_totals, voting_held

# C.2: the TTL of `users` removes a tombstone 24 hours after the deletion, long after the last
# token issued before it has expired.
TOMBSTONE_HOURS = 24


class Accounts(UseCase):
    def __init__(self, deps: Deps, posts: Posts):
        super().__init__(deps)
        self.posts = posts

    def account_of(self, reader: Transaction, uid: str) -> UserRecord | None:
        """The account's record, or None before the account has agreed to the privacy notice,
        read through `reader`: the store, or a transaction as its first read. A deleted account
        has a tombstone in its record's place (4.1.7): its token, valid until it expires, is
        refused as unauthorized, and no call makes the record again (FR-VT-6)."""
        found = reader.get_user(uid)
        if isinstance(found, Tombstone):
            raise ServiceError("unauthorized", "The account was deleted.")
        return found

    def consent(self, version: str, identity: Identity) -> None:
        """POST /me/consent (4.1.7): the account agreed to `version` of the privacy notice, which
        must be the current one. One transaction reads the account's record and, unless it already
        holds this version, writes it: made here when there is none, with the version and the
        server's time of receipt. Repeating the call keeps the time of the first agreement; a later
        version of the notice replaces both. Each write also records the token's email_verified
        (table 4.3)."""
        if version != self.settings.privacy_notice_version:
            raise ServiceError("invalid_request", "Not the current version of the privacy notice.")
        now = iso(self.now())

        def txn(tx: Transaction) -> None:
            user = self.account_of(tx, identity.uid)
            if user is not None and user.privacy_notice_version == version:
                return
            if user is None:
                user = UserRecord(
                    uid=identity.uid,
                    email=identity.email,
                    display_name=identity.name if identity.google else None,
                    photo_url=identity.picture if identity.google else None,
                    created_at=now,
                )
            user.email_verified = identity.email_verified
            user.privacy_notice_version = version
            user.consented_at = now
            tx.put_user(user)

        self.store.transaction(txn)

    def me(self, identity: Identity) -> dict:
        """GET /me: the account's record. Before the account has agreed to the privacy notice there
        is none, and the answer comes from the token alone, with what an account without a record
        has (no settled vote, new: `_standing`). It writes nothing."""
        user = self.account_of(self.store, identity.uid)
        if user is None:
            return {
                "uid": identity.uid,
                "email": identity.email,
                "email_verified": identity.email_verified,
                "display_name": None,
                "photo_url": None,
                **self._standing(0, 0),
                "created_at": None,
                "privacy_notice_version": None,
            }
        return {
            "uid": user.uid,
            "email": user.email,
            "email_verified": identity.email_verified,
            "display_name": user.display_name,
            "photo_url": user.photo_url,
            **self._standing(user.r, user.s),
            "created_at": user.created_at,
            "privacy_notice_version": user.privacy_notice_version,
        }

    def _standing(self, r: int, s: int) -> dict:
        """What an account's two counts say of it: its reputation (FR-CR-6), whether it is new
        (FR-VT-3), and the private record its owner reads (4.1.6.8), which is the counts
        themselves: `r`, its votes a settled fact-check agreed with, and `s`, those it did
        not."""
        new = self.pipeline.crowd.is_new(r, s)
        return {
            "reputation": self.pipeline.crowd.reputation(r, s),
            "is_new_account": new,
            "record": {"new_account": new, "matched": r, "missed": s},
        }

    def delete_me(self, identity: Identity) -> None:
        """DELETE /me in three steps (4.1.7, C.2), ordered by what a failure leaves behind: the
        database before the identity, so after any failure the user can still sign in and delete
        again.

        1. The tombstone replaces the account's record, whether or not there is one: the personal
           data and the reputation go, and a token issued before the deletion is refused.
        2. The account's votes are released, one transaction each (`release_votes`).
        3. The account is deleted at the identity provider.

        A step that fails answers 503 with retry_after (the store's own failure is
        StoreUnavailable, which the API answers so); the client sends the request again, which runs
        from the start and does again only what is left: a released vote no longer comes back from
        the query, and an identity already deleted counts as deleted."""
        uid = identity.uid
        now = self.now()
        self.store.put_tombstone(
            Tombstone(uid, iso(now), stamp(now + timedelta(hours=TOMBSTONE_HOURS)))
        )
        self.release_votes(uid)
        started = time.monotonic()
        try:
            self.delete_identity(uid)
        except Exception as error:
            # Firebase Authentication is an external call of the request line (4.2.5).
            record_call("auth", started, "error")
            self.metrics.event("external_failure", dependency="auth", kind="error")
            raise ServiceError(
                "service_unavailable",
                "The account could not be deleted yet; try again.",
                retry_after=self.settings.service_retry_after_s,
            ) from error
        record_call("auth", started)

    def release_votes(self, uid: str) -> int:
        """Takes the account's votes away from it, one transaction per vote, because releasing a
        vote may change its post and one transaction cannot hold every post an account voted on
        (4.1.7). Deleting an account runs it; voiding an account runs the same per-vote
        transaction with its own rule for closed posts (voiding.py). Returns how many votes it
        handled; a vote an earlier run handled is not counted again."""
        handled = 0
        for own in self.store.votes_of(uid):

            def txn(tx: Transaction, post_id: str = own.post_id) -> bool:
                return self._release(tx, post_id, uid)

            if self.store.transaction(txn):
                handled += 1
        return handled

    def _release(self, tx: Transaction, post_id: str, uid: str) -> bool:
        """One vote (4.1.4, 4.1.7). Three reads, the vote by its key, the post and the post's
        latest history entry, then the writes:

        - the vote is gone (an earlier attempt handled it): nothing;
        - the post no longer exists: the vote is deleted;
        - voting on the post has closed (a fact-check verdict applies, or a correction holds it
          until the next Malaysian day, 4.2.5): the vote is written again under a random key
          without the account, and the original is deleted; the post's totals and its history do
          not move, so past scores still match the history (FR-HS-5), and no second votes entry
          opens on the correction's day (I5);
        - the post is open: the vote's weight and count come out of the post's totals, the score
          is blended again and the change logged in the day's votes entry, and the vote is
          deleted. An anonymous vote left in the totals would count the same person twice once
          they signed up again and voted on the post (4.1.4)."""
        vote = tx.get_vote(post_id, uid)
        if vote is None:
            return False
        record = tx.get_post(post_id)
        last = tx.get_entry(post_id, record.history_seq) if record and record.history_seq else None
        if record is None or record.score is None:
            tx.delete_vote(post_id, uid)
            return True
        closed = record.score["basis"] == "fact_check"
        if closed or voting_held(record, day_of(self.now())):
            tx.put_vote(self._anonymous(vote))
            tx.delete_vote(post_id, uid)
            return True
        self.withdraw(tx, record, vote, last)
        return True

    def withdraw(
        self, tx: Transaction, record: PostRecord, vote: VoteRecord, last: HistoryEntry | None
    ) -> None:
        """The writes that take a vote out of an open post (4.1.4), after the caller's reads: its
        weight and count leave the post's totals, the score is blended again and the change goes
        into the day's votes entry (`last` is the post's latest entry), and the vote is deleted.
        Deleting an account and voiding one both end here."""
        leave_totals(record, vote)
        self.posts.apply_score(tx, record, "votes", last)
        tx.delete_vote(vote.post_id, vote.uid)
        tx.put_post(record)

    @staticmethod
    def _anonymous(vote: VoteRecord) -> VoteRecord:
        """The vote without the account; the store gives it a random key (FR-HS-5)."""
        return replace(vote, uid=None, anonymised=True)
