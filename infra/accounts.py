"""The accounts of the tests in Firebase Authentication (system design 4.3.5, appendix D): the two
test accounts, one with its email verified and one without, and the accounts of the user test's
participants, which carry the participant number as the custom claim `participant` (the backend's
Verifier reads it, 4.1.7).

    python infra/accounts.py accounts <email of the verified one> <email of the unverified one>
    python infra/accounts.py participant <email> <number>

infra/05-test-accounts.sh runs it with the project of the env file. The addresses are arguments,
never in the repository. An account that exists is left as it is: nothing is reset. A new one gets
a generated password, printed here once and stored nowhere; hand it to the person over a private
channel. The participant number is written into the claims, and the account's other claims stay.

Every function takes the Firebase Admin `auth` module it uses, so the tests give it a stand-in.
"""

import os
import re
import secrets
import sys

# The backend's rule for a participant number (backend/api/verifier.py): it becomes part of a
# document's key, feedback/{post_id}__{participant}.
PARTICIPANT = re.compile(r"[A-Za-z0-9_-]{1,32}")


def new_password() -> str:
    """A random password for a new account, about 144 bits."""
    return secrets.token_urlsafe(18)


def find(auth, email: str):
    """The account with this address, or None."""
    try:
        return auth.get_user_by_email(email)
    except auth.UserNotFoundError:
        return None


def ensure_account(auth, email: str, verified: bool, out) -> object:
    """The account with this address; created, with a printed password, when there is none."""
    user = find(auth, email)
    if user is not None:
        out.write(f"{email}: exists, left as it is\n")
        return user
    password = new_password()
    user = auth.create_user(email=email, email_verified=verified, password=password)
    state = "verified" if verified else "not verified"
    out.write(f"{email}: created, email {state}, password {password} (shown once)\n")
    return user


def ensure_test_accounts(auth, verified_email: str, unverified_email: str, out) -> None:
    """4.3.5: the two test accounts, one verified and one not."""
    ensure_account(auth, verified_email, True, out)
    ensure_account(auth, unverified_email, False, out)


def ensure_participant(auth, email: str, number: str, out) -> None:
    """A participant's account, created when missing (the email is verified by the person, as
    for anyone who signs up), with the participant number added to its claims."""
    if not PARTICIPANT.fullmatch(number):
        raise ValueError("a participant number is letters, digits, - and _, 32 at most")
    user = ensure_account(auth, email, False, out)
    claims = dict(user.custom_claims or {})
    claims["participant"] = number
    auth.set_custom_user_claims(user.uid, claims)
    out.write(f"{email}: participant {number}\n")


USAGE = (
    "usage: accounts.py accounts <verified email> <unverified email>\n"
    "       accounts.py participant <email> <number>\n"
)


def well_formed(args: list[str]) -> bool:
    """A command and its two arguments."""
    return len(args) == 3 and args[0] in ("accounts", "participant")


def run(auth, args: list[str], out) -> int:
    """The command line, on a given `auth`."""
    if not well_formed(args):
        sys.stderr.write(USAGE)
        return 2
    if args[0] == "accounts":
        ensure_test_accounts(auth, args[1], args[2], out)
    else:
        ensure_participant(auth, args[1], args[2], out)
    return 0


def firebase_auth(project_id: str):
    """Firebase Admin's `auth`, on the project, under the administrator's Application Default
    Credentials (gcloud auth application-default login)."""
    import firebase_admin
    from firebase_admin import auth

    firebase_admin.initialize_app(options={"projectId": project_id})
    return auth


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not well_formed(args):
        sys.stderr.write(USAGE)
        return 2
    project_id = os.environ.get("GCP_PROJECT_ID", "")
    if not project_id:
        sys.stderr.write("GCP_PROJECT_ID is not set: run infra/05-test-accounts.sh\n")
        return 2
    return run(firebase_auth(project_id), args, sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
