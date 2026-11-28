"""Account (figure 4.1, service layer: me, my votes, delete): the account's record, made on its
first signed-in call, GET /me and DELETE /me; the account's votes are listed by Votes (vote.py)."""

from datetime import datetime, timedelta

from ..adapters.store import UserRecord
from ..times import iso
from .base import UseCase
from .identity import Identity


class Accounts(UseCase):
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
            "reputation": self.pipeline.crowd.reputation(user.right, user.wrong),
            "is_new_account": self.is_new(user),
            "created_at": user.created_at,
        }

    def delete_me(self, identity: Identity) -> None:
        """FR-VT-6, FR-HS-5: personal data goes; votes stay, under an anonymous key, in this order:
        the votes, the account's record, then the identity.
        """
        self.store.anonymise_votes(identity.uid)
        self.store.delete_user(identity.uid)
        self.delete_identity(identity.uid)
