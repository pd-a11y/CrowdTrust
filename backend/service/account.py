"""Account (figure 4.1, service layer: consent, me, delete): the account's record, made when the
account agrees to the privacy notice (4.1.7), GET /me and DELETE /me; the account's votes are
listed by Votes (vote.py)."""

from datetime import datetime, timedelta

from ..adapters.store import Transaction, UserRecord
from ..times import iso
from .base import UseCase
from .errors import ServiceError
from .identity import Identity


class Accounts(UseCase):
    def consent(self, version: str, identity: Identity) -> None:
        """POST /me/consent (4.1.7): the account agreed to `version` of the privacy notice, which
        must be the current one. One transaction reads the account's record and, unless it already
        holds this version, writes it: made here when there is none, with the version and the
        server's time of receipt. Repeating the call keeps the time of the first agreement; a later
        version of the notice replaces both."""
        if version != self.settings.privacy_notice_version:
            raise ServiceError("invalid_request", "Not the current version of the privacy notice.")
        now = iso(self.now())

        def txn(tx: Transaction) -> None:
            user = tx.get_user(identity.uid)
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
            user.privacy_notice_version = version
            user.consented_at = now
            tx.put_user(user)

        self.store.run(txn)

    def is_new(self, user: UserRecord) -> bool:
        created = datetime.fromisoformat(user.created_at)
        return self.now() - created < timedelta(days=self.settings.new_account_days)

    def me(self, identity: Identity) -> dict:
        """GET /me: the account's record. Before the account has agreed to the privacy notice there
        is none, and the answer comes from the token alone, with what an account without a record
        has (no settled vote, new). It writes nothing."""
        user = self.store.get_user(identity.uid)
        if user is None:
            return {
                "uid": identity.uid,
                "email": identity.email,
                "email_verified": identity.email_verified,
                "display_name": None,
                "photo_url": None,
                "reputation": self.pipeline.crowd.reputation(0, 0),
                "is_new_account": True,
                "created_at": None,
                "privacy_notice_version": None,
            }
        return {
            "uid": user.uid,
            "email": user.email,
            "email_verified": identity.email_verified,
            "display_name": user.display_name,
            "photo_url": user.photo_url,
            "reputation": self.pipeline.crowd.reputation(user.right, user.wrong),
            "is_new_account": self.is_new(user),
            "created_at": user.created_at,
            "privacy_notice_version": user.privacy_notice_version,
        }

    def delete_me(self, identity: Identity) -> None:
        """FR-VT-6, FR-HS-5: personal data goes; votes stay, under an anonymous key, in this order:
        the votes, the account's record, then the identity.
        """
        self.store.anonymise_votes(identity.uid)
        self.store.delete_user(identity.uid)
        self.delete_identity(identity.uid)
