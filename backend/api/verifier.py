"""The caller's identity (figure 4.1, API layer): Firebase ID tokens on vote and account calls
(FR-VT-1, NFR-SC-1), and Cloud Scheduler's OIDC tokens on the internal routes (NFR-SC-5, system
design 4.1.3).

Firebase: no key file; verifying needs only the project ID.

The scheduler attaches a Google-signed OIDC token whose audience is this service's URL. Only the
scheduler's service account is accepted; anything else is 401.
"""

import logging
import re
from typing import Protocol

from .. import logs
from ..service.identity import Identity

log = logging.getLogger(logs.LOGGER)

# A participant number becomes part of a document's key (feedback/{post_id}__{participant}).
PARTICIPANT = re.compile(r"[A-Za-z0-9_-]{1,32}")


class InvalidToken(Exception):
    """The token is wrong or has expired: the caller must sign in again. Its signature, issuer,
    audience and expiry are checked (table 4.6); whether it was revoked is not."""


class VerifierUnavailable(Exception):
    """The identity provider's public keys could not be fetched, so no token can be verified for
    now (table 4.9): the token may well be good, and the caller is not signed out."""


def participant_of(claims: dict) -> str | None:
    """The user-test participant number, from the custom claim `participant` that the test
    accounts carry (4.1.7): letters, digits, - and _, 32 at most, as a string or a whole number.
    Anything else is no participant, and a claim that is set but cannot be used is logged, so a
    mistake in a test account shows."""
    value = claims.get("participant")
    if value is None:
        return None
    usable = isinstance(value, str | int) and not isinstance(value, bool)
    text = str(value).strip() if usable else ""
    if PARTICIPANT.fullmatch(text):
        return text
    log.warning("participant claim ignored: letters, digits, - and _ only, 32 at most")
    return None


class Verifier(Protocol):
    def verify(self, token: str) -> Identity: ...
    def delete_user(self, uid: str) -> None: ...


class FirebaseVerifier:
    """Deleting users on Cloud Run uses the service account (application default credentials)."""

    def __init__(self, project_id: str):
        self._project_id = project_id
        self._app = None

    def _firebase(self):
        import firebase_admin
        from firebase_admin import auth

        if self._app is None:
            options = {"projectId": self._project_id} if self._project_id else None
            self._app = firebase_admin.initialize_app(options=options, name="crowdtrust")
        return auth, self._app

    def verify(self, token: str) -> Identity:
        auth, app = self._firebase()
        try:
            claims = auth.verify_id_token(token, app=app)
        except auth.CertificateFetchError as error:
            # Raised for a transport error or an answer other than 200 from Google's key URL,
            # once the cached keys have expired (firebase_admin._token_gen).
            raise VerifierUnavailable(str(error)) from error
        except Exception as error:
            raise InvalidToken(str(error)) from error
        return Identity(
            uid=claims["uid"],
            email=claims.get("email", ""),
            email_verified=bool(claims.get("email_verified")),
            google=claims.get("firebase", {}).get("sign_in_provider") == "google.com",
            name=claims.get("name"),
            picture=claims.get("picture"),
            participant=participant_of(claims),
        )

    def delete_user(self, uid: str) -> None:
        """Deletes the account at Firebase Authentication. One that no longer exists counts as
        deleted, so a retry of DELETE /me after a lost answer ends in 204 (4.1.7)."""
        auth, app = self._firebase()
        try:
            auth.delete_user(uid, app=app)
        except auth.UserNotFoundError:
            return


class SchedulerVerifier(Protocol):
    def verify(self, token: str) -> None: ...


class GoogleOidcVerifier:
    def __init__(self, audience: str, service_account: str):
        self._audience = audience
        self._service_account = service_account

    def verify(self, token: str) -> None:
        from google.auth.transport import requests
        from google.oauth2 import id_token

        try:
            claims = id_token.verify_oauth2_token(
                token, requests.Request(), audience=self._audience
            )
        except Exception as error:
            raise InvalidToken(str(error)) from error
        if not claims.get("email_verified") or claims.get("email") != self._service_account:
            raise InvalidToken("not the scheduler's service account")
