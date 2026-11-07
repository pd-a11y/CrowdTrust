#!/usr/bin/env bash
# Once per project, and again when a schedule in config/prod.env changes: the three Cloud Scheduler
# jobs of system design 4.1.3 and 4.2.5, each a POST to an internal route with an OIDC token for the
# service's URL (NFR-SC-5). The attempt deadline equals the service's request timeout, retries are
# three with a minute's backoff (4.2.3). A job whose target is not deployed yet fails its attempts
# until it is. Pausing them is the second step of decommissioning (docs/decommissioning.md).
#
#   infra/04-scheduler.sh

source "$(dirname "$0")/lib.sh"

job() { # name, schedule, path, description
  local name=$1 schedule=$2 path=$3 description=$4 verb
  if gcloud scheduler jobs describe "$name" --location "$GCP_REGION" >/dev/null 2>&1; then
    verb=update
  else
    verb=create
  fi
  gcloud scheduler jobs "$verb" http "$name" --location "$GCP_REGION" \
    --schedule "$schedule" --time-zone "$SCHEDULER_TIME_ZONE" \
    --uri "$SERVICE_URL$path" --http-method POST \
    --oidc-service-account-email "$SCHEDULER_SERVICE_ACCOUNT" --oidc-token-audience "$SERVICE_URL" \
    --attempt-deadline "${CLOUD_RUN_TIMEOUT}s" --max-retry-attempts 3 --min-backoff 60s --max-backoff 600s \
    --description "$description" --quiet >/dev/null
  echo "$name: '$schedule' $SCHEDULER_TIME_ZONE -> POST $SERVICE_URL$path ($verb)"
}

say "The three jobs"
job crowdtrust-recheck "$SCHEDULE_RECHECK" /internal/recheck \
  "UC-09: fact-checks searched again for posts without a verdict; also the IP records' review (UC-15)"
job crowdtrust-chain-batch "$SCHEDULE_CHAIN_BATCH" /internal/chain/batch \
  "UC-10: earlier batches settled, pending first scores and verdicts sent to CrowdTrustAudit"
job crowdtrust-chain-daily "$SCHEDULE_CHAIN_DAILY" /internal/chain/daily \
  "FR-HS-7: the day's vote entries closed, the Merkle root anchored and recorded"
