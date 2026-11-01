"""Firebase ID tokens (FR-VT-1, NFR-SC-1). No key file: verifying needs only the project ID (D2)."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Identity:
    uid: str
    email: str
    email_verified: bool
    google: bool
    name: str | None = None
    picture: str | None = None


class InvalidToken(Exception):
    pass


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
        except Exception as error:
            raise InvalidToken(str(error)) from error
        return Identity(
            uid=claims["uid"],
            email=claims.get("email", ""),
            email_verified=bool(claims.get("email_verified")),
            google=claims.get("firebase", {}).get("sign_in_provider") == "google.com",
            name=claims.get("name"),
            picture=claims.get("picture"),
        )

    def delete_user(self, uid: str) -> None:
        auth, app = self._firebase()
        auth.delete_user(uid, app=app)
