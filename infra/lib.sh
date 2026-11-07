#!/usr/bin/env bash
# Shared by the infra/ scripts: the repository root, config/prod.env, and the names derived from it
# by infra/config.py. Source it. Needs gcloud on PATH and a signed-in owner of the project
# (gcloud auth login); nothing here is a key.

set -euo pipefail

INFRA_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$INFRA_DIR/.." && pwd)"
PROD_ENV="$ROOT/config/prod.env"

if command -v python3 >/dev/null 2>&1; then PYTHON=python3; else PYTHON=python; fi

# KEY=value lines; a value runs to the end of its line (a cron schedule has spaces).
while IFS='=' read -r key value; do
  export "$key=$value"
done < <(grep -E '^[A-Z_]+=' "$PROD_ENV" | tr -d '\r')

"$PYTHON" "$INFRA_DIR/config.py" check >/dev/null

if [ -z "${GCP_PROJECT_ID:-}" ]; then
  echo "config/prod.env: set GCP_PROJECT_ID first" >&2
  exit 1
fi
# The scripts never change the admin's gcloud configuration: the project is set for this process.
export CLOUDSDK_CORE_PROJECT="$GCP_PROJECT_ID"

if [ -z "${GCP_PROJECT_NUMBER:-}" ]; then
  GCP_PROJECT_NUMBER="$(gcloud projects describe "$GCP_PROJECT_ID" --format 'value(projectNumber)')"
  export GCP_PROJECT_NUMBER
  echo "config/prod.env: GCP_PROJECT_NUMBER is empty; the project's number is $GCP_PROJECT_NUMBER, put it there" >&2
fi

# The derived names (config.py takes GCP_PROJECT_NUMBER from the environment when the file lacks it).
while IFS='=' read -r key value; do
  export "$key=$value"
done < <("$PYTHON" "$INFRA_DIR/config.py" env)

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
