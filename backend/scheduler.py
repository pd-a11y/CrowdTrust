"""Cloud Scheduler's OIDC tokens on the internal routes (NFR-SC-5, system design 4.1.3).

The scheduler attaches a Google-signed OIDC token whose audience is this service's URL. Only the
scheduler's
service account is accepted; anything else is 401.
"""

from typing import Protocol

from .auth import InvalidToken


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
