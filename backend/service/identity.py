"""«record» Identity (figure 4.4): who is calling, as the API layer's Verifier found it from a
Firebase ID token. The service works with it; it knows nothing of tokens."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Identity:
    uid: str
    email: str
    email_verified: bool
    google: bool
    name: str | None = None
    picture: str | None = None
