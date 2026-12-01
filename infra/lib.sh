#!/usr/bin/env bash
# Shared by the infra/ scripts: the repository root, config/prod.env, and the names derived from it
# by infra/config.py. Source it. Needs gcloud on PATH and a signed-in owner of the project
# (gcloud auth login); nothing here is a key.

set -euo pipefail

INFRA_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$INFRA_DIR/.." && pwd)"
# The env file: config/prod.env, or the copy CROWDTRUST_ENV_FILE names, for a throwaway project in
# which the decommissioning list is rehearsed (docs/decommissioning.md). It is exported so that
# infra/config.py, run below, reads the same file.
PROD_ENV="${CROWDTRUST_ENV_FILE:-$ROOT/config/prod.env}"
export CROWDTRUST_ENV_FILE="$PROD_ENV"

# The Python of the scripts: python3, else python. A name counts only when it starts an
# interpreter: on Windows `python3` can be the Microsoft Store's placeholder, which is on PATH and
# runs nothing.
PYTHON=""
for candidate in python3 python; do
  if "$candidate" -c "" >/dev/null 2>&1; then
    PYTHON="$candidate"
    break
  fi
done
if [ -z "$PYTHON" ]; then
  echo "No Python runs here: neither python3 nor python on PATH starts an interpreter" >&2
  exit 1
fi

# KEY=value lines; a value runs to the end of its line (a cron schedule has spaces).
while IFS='=' read -r key value; do
  export "$key=$value"
done < <(grep -E '^[A-Z_]+=' "$PROD_ENV" | tr -d '\r')

"$PYTHON" "$INFRA_DIR/config.py" check >/dev/null

# The Firestore database in use (C.4): (default), or the new database a restore wrote (4.2.5). An
# empty value means (default), as it does for the service (backend/settings.py).
export FIRESTORE_DATABASE="${FIRESTORE_DATABASE:-(default)}"

if [ -z "${GCP_PROJECT_ID:-}" ]; then
  echo "$PROD_ENV: set GCP_PROJECT_ID first" >&2
  exit 1
fi
# The scripts never change the admin's gcloud configuration: the project is set for this process.
export CLOUDSDK_CORE_PROJECT="$GCP_PROJECT_ID"

if [ -z "${GCP_PROJECT_NUMBER:-}" ]; then
  GCP_PROJECT_NUMBER="$(gcloud projects describe "$GCP_PROJECT_ID" --format 'value(projectNumber)')"
  export GCP_PROJECT_NUMBER
  echo "$PROD_ENV: GCP_PROJECT_NUMBER is empty; the project's number is $GCP_PROJECT_NUMBER, put it there" >&2
fi

# The derived names (config.py takes GCP_PROJECT_NUMBER from the environment when the file lacks it).
# Python on Windows ends its lines with CR LF: the CR is dropped, or it would end every name.
while IFS='=' read -r key value; do
  export "$key=$value"
done < <("$PYTHON" "$INFRA_DIR/config.py" env | tr -d '\r')

say() { printf '\n== %s\n' "$*"; }

# A service account, created once; a later run finds it.
ensure_service_account() { # name, display name
  local email="$1@$GCP_PROJECT_ID.iam.gserviceaccount.com"
  if gcloud iam service-accounts describe "$email" >/dev/null 2>&1; then
    echo "$email exists"
  else
    gcloud iam service-accounts create "$1" --display-name "$2" --quiet
  fi
}

# A project role for a member; add-iam-policy-binding is idempotent.
grant_project_role() { # member, role
  gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" --member "$1" --role "$2" \
    --condition None --quiet >/dev/null
  echo "$2 -> $1"
}

# Google Cloud refuses a change to a resource while an earlier change to it is still settling, with
# ABORTED: a database's settings, for one, in the first moments after the database is created. Such
# a command is tried again, SETTLE_TRIES times in all, SETTLE_WAIT_S seconds apart. Any other
# failure, and the last refusal, end with the command's own message and status. What the command
# prints is passed on as it is.
SETTLE_TRIES=8
SETTLE_WAIT_S=15
once_settled() { # command...
  local try=1 errors status
  while true; do
    status=0
    { errors="$("$@" 2>&1 >&3)"; } 3>&1 || status=$?
    if [ "$status" -eq 0 ]; then
      if [ -n "$errors" ]; then printf '%s\n' "$errors" >&2; fi
      return 0
    fi
    if [[ "$errors" != *ABORTED* ]] || [ "$try" -ge "$SETTLE_TRIES" ]; then
      printf '%s\n' "$errors" >&2
      if [[ "$errors" == *ABORTED* ]]; then
        echo "Refused $try times while an earlier change settles. Run the script again in a few minutes: it finds what exists." >&2
      fi
      return "$status"
    fi
    echo "refused while an earlier change settles (try $try of $SETTLE_TRIES): again in $SETTLE_WAIT_S s" >&2
    sleep "$SETTLE_WAIT_S"
    try=$((try + 1))
  done
}
