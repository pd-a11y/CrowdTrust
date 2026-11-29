"""«record» Identity (figure 4.4): who is calling, as the API layer's Verifier found it from a
Firebase ID token. The service works with it; it knows nothing of tokens.

`participant` is the user-test participant number that the test accounts carry as a Firebase custom
claim (4.1.7): the answers to "Was this explanation helpful?" are stored under it, never under the
account (FR-CL-7). None for every other account."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Identity:
    uid: str
    email: str
    email_verified: bool
    google: bool
    name: str | None = None
    picture: str | None = None
    participant: str | None = None
