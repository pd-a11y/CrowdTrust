"""Vote (figure 4.1, service layer): one transaction writes the vote, the new score and today's
history entry (4.1.4); and an account's own votes."""

from ..adapters.store import Transaction, VoteRecord
from ..times import day_of, iso
from .account import Accounts
from .base import Deps, UseCase
from .errors import ServiceError
from .identity import Identity
from .posts import Posts, voting_held
from .scoring import thousandths
from .settlement import how_settled


class Votes(UseCase):
    def __init__(self, deps: Deps, posts: Posts, accounts: Accounts):
        super().__init__(deps)
        self.posts = posts
        self.accounts = accounts

    def vote(self, post_id: str, choice: str, identity: Identity) -> dict:
        """One vote (4.2.2). The email rule comes first, outside the transaction. The transaction
        reads the account's record first: a deleted account (a tombstone) or a disabled one is
        refused as unauthorized (4.1.7, C.2); an account whose record does not hold the current
        version of the privacy notice (no record, no version, or an older one) is refused with
        consent_required (table B-2). Either refusal writes nothing (4.1.7): the client shows the
        notice and, once the account agrees, sends the vote again.

        The account's record keeps email_verified as the service last saw it (table 4.3). An
        account that signed up with a password agreed to the notice before it verified its email,
        so its record says False; the vote is the first thing only a verified account may do, so
        a vote whose token disagrees with the record writes the record too. Only that vote does:
        every other vote writes what it wrote before."""
        if not identity.email_verified:
            raise ServiceError("email_not_verified", "Verify the email first.")

        def txn(tx: Transaction):
            # Four reads (the account, the post, this account's vote, the day's entry), then three
            # writes (4.1.4, C.1), and a fourth, the account's record, only when its
            # email_verified differs from the token's (table 4.3).
            user = self.accounts.account_of(tx, identity.uid)
            if user is not None and user.disabled_at:
                # Disabled by voiding a group of accounts (C.2): refused like a deleted account,
                # before anything else is read, writing nothing.
                raise ServiceError("unauthorized", "The account is disabled.")
            current = self.settings.privacy_notice_version
            if user is None or user.privacy_notice_version != current:
                raise ServiceError("consent_required", "Agree to the current privacy notice first.")
            record = tx.get_post(post_id)
            if record is None or record.score is None:
                raise ServiceError("not_found", "No such post.")
            if record.score["basis"] == "fact_check":
                raise ServiceError("voting_closed", "A verdict is published.")
            if voting_held(record, day_of(self.now())):
                # 4.2.5, I5: a correction closed today's votes entry; votes come back tomorrow.
                raise ServiceError(
                    "voting_closed", f"Voting reopens on {record.voting_reopens_on}."
                )
            if tx.get_vote(post_id, user.uid) is not None:
                raise ServiceError("already_voted", "One vote per post.")
            last = tx.get_entry(post_id, record.history_seq) if record.history_seq else None
            # The crowd module decides the weight, the new-account cap included (FR-VT-3, C.2);
            # the reputation is kept on the vote as it was when cast.
            crowd = self.pipeline.crowd
            standing = crowd.reputation(user.r, user.s)
            weight = crowd.vote_weight(user.r, user.s, self.settings.new_account_cap)
            # 4.1.5: weights are kept and added as whole thousandths, converted once, here.
            vote = VoteRecord(
                post_id,
                user.uid,
                choice,
                thousandths(weight),
                iso(self.now()),
                thousandths(standing),
            )
            weight = vote.weight
            if choice == "real":
                record.real_weight += weight
                record.real_votes += 1
            else:
                record.fake_weight += weight
                record.fake_votes += 1
            self.posts.apply_score(tx, record, "votes", last)
            tx.put_vote(vote)
            tx.put_post(record)
            if user.email_verified != identity.email_verified:
                user.email_verified = identity.email_verified
                tx.put_user(user)
            return record, vote

        record, vote = self.store.transaction(txn)
        result = self.posts.result(record, identity, vote)
        return {
            "post_id": post_id,
            "vote": choice,
            "score": result["score"],
            "reasons": result["reasons"],
            "crowd": result["crowd"],
        }

    def my_votes(self, identity: Identity) -> dict:
        """GET /me/votes: the account's votes, newest first, as the store orders them, each with
        its post's score now and how it stands with a published fact-check (4.1.6.8). One read
        of the votes, then one of each vote's post, and no transaction around them: a verdict
        settled between the two reads shows its vote as not counted until the next request."""
        votes = []
        for own in self.store.votes_of(identity.uid):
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
                    "settlement": how_settled(own, record),
                }
            )
        return {"votes": votes}
