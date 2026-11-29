#!/usr/bin/env bash
# Once per project, after the first deployment, and again when a schedule in config/prod.env
# changes: the three Cloud Scheduler jobs of system design 4.1.3 and 4.2.5, each a POST to an
# internal route of the internal service (CLOUD_RUN_JOBS_SERVICE) with an OIDC token whose audience
# is that service's URL (NFR-SC-5). The scheduler's account is granted Cloud Run Invoker on that
# service only (C.2): the platform checks the token and the grant, then the application checks the
# token again. The attempt deadline equals the internal service's request timeout (C.4), retries
# are three with a minute's backoff (4.2.3). Pausing them is maintenance mode's first step
# (infra/maintenance.sh) and the second step of decommissioning (docs/decommissioning.md).
#
#   infra/04-scheduler.sh

source "$(dirname "$0")/lib.sh"

# The internal service is created by the first deployment (docs/setup/deployment.md); the grant
# needs it, so the script stops here, before changing anything, when it is not there yet.
if ! gcloud run services describe "$CLOUD_RUN_JOBS_SERVICE" --region "$GCP_REGION" >/dev/null 2>&1; then
  echo "$CLOUD_RUN_JOBS_SERVICE is not deployed in $GCP_REGION yet: merge to main first (the CD workflow" >&2
  echo "creates it), then run infra/04-scheduler.sh again. Nothing was changed." >&2
  exit 1
fi

say "Cloud Run Invoker on $CLOUD_RUN_JOBS_SERVICE for the scheduler's account, and for no one else"
gcloud run services add-iam-policy-binding "$CLOUD_RUN_JOBS_SERVICE" --region "$GCP_REGION" \
  --member "serviceAccount:$SCHEDULER_SERVICE_ACCOUNT" --role roles/run.invoker --quiet >/dev/null
echo "roles/run.invoker on $CLOUD_RUN_JOBS_SERVICE -> $SCHEDULER_SERVICE_ACCOUNT"

job() { # name, schedule, path, description
  local name=$1 schedule=$2 path=$3 description=$4 verb
  if gcloud scheduler jobs describe "$name" --location "$GCP_REGION" >/dev/null 2>&1; then
    verb=update
  else
    verb=create
  fi
  gcloud scheduler jobs "$verb" http "$name" --location "$GCP_REGION" \
    --schedule "$schedule" --time-zone "$SCHEDULER_TIME_ZONE" \
    --uri "$JOBS_SERVICE_URL$path" --http-method POST \
    --oidc-service-account-email "$SCHEDULER_SERVICE_ACCOUNT" --oidc-token-audience "$JOBS_SERVICE_URL" \
    --attempt-deadline "${CLOUD_RUN_JOBS_TIMEOUT}s" --max-retry-attempts 3 --min-backoff 60s --max-backoff 600s \
    --description "$description" --quiet >/dev/null
  echo "$name: '$schedule' $SCHEDULER_TIME_ZONE -> POST $JOBS_SERVICE_URL$path ($verb)"
}

say "The three jobs"
job crowdtrust-recheck "$SCHEDULE_RECHECK" /internal/recheck \
  "UC-09: fact-checks searched again for posts without a verdict; also the IP records' review (UC-15)"
job crowdtrust-chain-batch "$SCHEDULE_CHAIN_BATCH" /internal/chain/batch \
  "UC-10: earlier batches settled, pending first scores and verdicts sent to CrowdTrustAudit"
job crowdtrust-chain-daily "$SCHEDULE_CHAIN_DAILY" /internal/chain/daily \
  "FR-HS-7: the day's vote entries closed, the Merkle root anchored and recorded"
