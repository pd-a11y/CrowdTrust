#!/usr/bin/env bash
# Maintenance mode (system design 4.2.5, docs/runbook.md section 2): for work that must stop writes,
# such as a database restore or a contract change. `on` pauses the three Cloud Scheduler jobs, then
# sets MAINTENANCE_MODE=true on both services; every public and internal route then answers 503
# with Retry-After 300 and /health goes on. `off` sets it back to false on both, then resumes the
# jobs. Without the pause the jobs would be retried against a service that refuses them, and "no
# writes" would not hold. Each service change is a new revision of the running image, with no
# build (C.8).
#
#   infra/maintenance.sh on|off|public-on
#
# `public-on` is for the end of the project (docs/decommissioning.md, step 2): MAINTENANCE_MODE=true
# on the public service only, and no job paused, so that the extensions still installed are refused
# while the internal service still closes the last day and sends its root. `off` undoes it as it
# undoes `on`.
#
# Cloud Scheduler pauses only a job that is ENABLED and resumes only one that is PAUSED (the
# reference pages of the API's pause and resume), so each job's state is read first: `on` pauses
# the jobs that run, `off` resumes the jobs that are paused, and the others are left as they are.
# After `public-on` no job is paused, so `off` resumes none. The state is read with
# `--format 'value(state)'`, the Job resource's field: to be confirmed on the real project.
#
# A merge to main meanwhile deploys the value in config/prod.env: set MAINTENANCE_MODE=true there
# too when the mode must outlast one.
#
# The new revision gets the traffic only where the service's traffic follows its latest revision,
# as it does after a deployment that finished. After a rollback, or a deployment that stopped
# half-way, the traffic is pinned to an older revision: the switch would not reach it, so the
# script stops before it changes anything and says which service is pinned.

source "$(dirname "$0")/lib.sh"

JOBS=(crowdtrust-recheck crowdtrust-chain-batch crowdtrust-chain-daily)
SERVICES=("$CLOUD_RUN_SERVICE" "$CLOUD_RUN_JOBS_SERVICE")

follows_latest() { # service: all of its traffic goes to its latest revision
  gcloud run services describe "$1" --region "$GCP_REGION" --format json | "$PYTHON" -c '
import json, sys
traffic = json.load(sys.stdin)["spec"].get("traffic") or []
sys.exit(0 if any(t.get("latestRevision") and t.get("percent") == 100 for t in traffic) else 1)'
}

reachable() { # services...: stops unless the switch would reach the serving revision of each
  local service pinned=0
  for service in "$@"; do
    if ! follows_latest "$service"; then
      echo "$service: its traffic is pinned to an older revision, so a new revision would get none." >&2
      pinned=1
    fi
  done
  if [ "$pinned" = 1 ]; then
    echo "Nothing was changed. Send the traffic to the latest revision first, once you are sure of it" >&2
    echo "(gcloud run services update-traffic <service> --region $GCP_REGION --to-latest), or let the" >&2
    echo "next deployment do it, then run this again (docs/runbook.md, section 2)." >&2
    exit 1
  fi
}

set_mode() { # true or false, then the services
  local mode="$1" service
  shift
  for service in "$@"; do
    gcloud run services update "$service" --region "$GCP_REGION" \
      --update-env-vars "MAINTENANCE_MODE=$mode" --quiet >/dev/null
    echo "$service: MAINTENANCE_MODE=$mode"
  done
}

job_state() { # job: ENABLED, PAUSED or another state of Cloud Scheduler's
  gcloud scheduler jobs describe "$1" --location "$GCP_REGION" --format 'value(state)' | tr -d '\r'
}

scheduler_jobs() { # pause or resume: each job in the state the action takes, the others left
  local action="$1" from name state
  if [ "$action" = pause ]; then from=ENABLED; else from=PAUSED; fi
  for name in "${JOBS[@]}"; do
    # Read in an assignment of its own: inside the test of the `if`, a failed describe would leave
    # the state empty with no error, and the script would go on with the job neither paused nor
    # resumed. Here `set -euo pipefail` (lib.sh) stops it.
    state="$(job_state "$name")"
    if [ "$state" = "$from" ]; then
      gcloud scheduler jobs "$action" "$name" --location "$GCP_REGION" --quiet >/dev/null
      echo "$name: ${action}d"
    else
      echo "$name: not $from, left as it is"
    fi
  done
}

case "${1:-}" in
  on)
    reachable "${SERVICES[@]}"
    say "The three jobs paused, then both services in maintenance"
    scheduler_jobs pause
    set_mode true "${SERVICES[@]}"
    ;;
  public-on)
    reachable "$CLOUD_RUN_SERVICE"
    say "The public service in maintenance; the internal service and the jobs go on"
    set_mode true "$CLOUD_RUN_SERVICE"
    ;;
  off)
    reachable "${SERVICES[@]}"
    say "Both services out of maintenance, then the paused jobs resumed"
    set_mode false "${SERVICES[@]}"
    scheduler_jobs resume
    ;;
  *)
    echo "usage: infra/maintenance.sh on|off|public-on" >&2
    exit 2
    ;;
esac
