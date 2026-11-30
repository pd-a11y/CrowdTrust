#!/usr/bin/env bash
# The accounts of the tests in Firebase Authentication (system design 4.3.5, appendix D), made by
# infra/accounts.py: the two test accounts, one with its email verified and one without; and
# a participant of the user test, whose number is the custom claim `participant` the backend reads
# (4.1.7). The addresses are arguments, never in the repository. A new account's password is
# generated and printed once, and stored nowhere. Safe to run again: an account that exists is
# left as it is, and a participant's number is set again.
#
#   infra/05-test-accounts.sh accounts <email of the verified one> <email of the unverified one>
#   infra/05-test-accounts.sh participant <email> <number>
#
# Before it: infra/01-project.sh; Email/Password sign-in turned on (docs/setup/firebase.md); the
# Python package firebase-admin (backend/requirements.txt) installed; and
# `gcloud auth application-default login` by an admin, whose account makes the accounts.
# The accounts are deleted with every other account at decommissioning (docs/decommissioning.md).

source "$(dirname "$0")/lib.sh"

# The Python lib.sh found must have the Admin SDK: the first one on PATH can be another
# interpreter (Anaconda's, say), where accounts.py would end in an ImportError.
if ! "$PYTHON" -c "import firebase_admin" >/dev/null 2>&1; then
  echo "$PYTHON ($(command -v "$PYTHON")) cannot import firebase_admin. Install the backend's packages" >&2
  echo "into it (\"$PYTHON\" -m pip install -r backend/requirements.txt), or put the Python that has" >&2
  echo "them first on PATH. Nothing was changed." >&2
  exit 1
fi

say "Firebase Authentication in $GCP_PROJECT_ID: the accounts of the tests (4.3.5)"
"$PYTHON" "$INFRA_DIR/accounts.py" "$@"
