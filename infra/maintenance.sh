#!/usr/bin/env bash
# Maintenance mode (system design 4.2.5, docs/runbook.md section 2): for work that must stop writes,
# such as a database restore or a contract change. `on` pauses the three Cloud Scheduler jobs, then
# sets MAINTENANCE_MODE=true on both services; every public and internal route then answers 503
# with Retry-After 300 and /health goes on. `off` sets it back to false on both, then resumes the
# jobs. Without the pause the jobs would be retried against a service that refuses them, and "no
# writes" would not hold. Each service change is a new revision of the running image, with no
# build (C.8).
#
#   infra/maintenance.sh on|off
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

reachable() { # stops unless the switch would reach the serving revision of both services
  local service pinned=0
  for service in "${SERVICES[@]}"; do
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

set_mode() { # true or false
  local service
  for service in "${SERVICES[@]}"; do
    gcloud run services update "$service" --region "$GCP_REGION" \
      --update-env-vars "MAINTENANCE_MODE=$1" --quiet >/dev/null
    echo "$service: MAINTENANCE_MODE=$1"
  done
}

scheduler_jobs() { # pause or resume
  local name
  for name in "${JOBS[@]}"; do
    gcloud scheduler jobs "$1" "$name" --location "$GCP_REGION" --quiet >/dev/null
    echo "$name: $1d"
  done
}

case "${1:-}" in
  on)
    reachable
    say "The three jobs paused, then both services in maintenance"
    scheduler_jobs pause
    set_mode true
    ;;
  off)
    reachable
    say "Both services out of maintenance, then the three jobs resumed"
    set_mode false
    scheduler_jobs resume
    ;;
  *)
    echo "usage: infra/maintenance.sh on|off" >&2
    exit 2
    ;;
esac
