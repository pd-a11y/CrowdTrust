#!/usr/bin/env bash
# Once per project (system design 4.1.9): the APIs, the image repository with its cleanup policy,
# the database with its backups, the bucket of the model weights, the bucket of the logs with the
# _Default sink pointed at it (4.1.7, C.2), the five service accounts, the Data Access audit logs
# of Firestore and Secret Manager (C.2), and the accounts' roles. Safe to run again: every step
# finds what exists.
#
#   infra/01-project.sh
#
# Before it: the project was created in the Firebase console (so Hosting and Authentication are
# on), billing is linked, config/prod.env names it, and `gcloud auth login` was done by an owner.
# After it: infra/02-secrets.sh, infra/03-github.sh, infra/04-scheduler.sh, infra/06-monitoring.sh,
# infra/05-test-accounts.sh.

source "$(dirname "$0")/lib.sh"

say "APIs"
gcloud services enable \
  run.googleapis.com artifactregistry.googleapis.com firestore.googleapis.com \
  secretmanager.googleapis.com cloudscheduler.googleapis.com \
  iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  cloudresourcemanager.googleapis.com serviceusage.googleapis.com \
  logging.googleapis.com monitoring.googleapis.com storage.googleapis.com \
  firebase.googleapis.com firebaserules.googleapis.com firebasehosting.googleapis.com \
  identitytoolkit.googleapis.com containerscanning.googleapis.com \
  billingbudgets.googleapis.com --quiet
# containerscanning: Artifact Analysis scans each image pushed; CD reads the result (4.3, D).
# billingbudgets: infra/06-monitoring.sh budget makes the monthly budget (table 4.10). A service
# just enabled can refuse calls for a while, so it is enabled here, long before 06 calls it; 06
# enables it again, which changes nothing.

say "Artifact Registry: $ARTIFACT_REPOSITORY in $GCP_REGION, keeping the five newest images (4.1.9)"
if ! gcloud artifacts repositories describe "$ARTIFACT_REPOSITORY" --location "$GCP_REGION" >/dev/null 2>&1; then
  gcloud artifacts repositories create "$ARTIFACT_REPOSITORY" --location "$GCP_REGION" \
    --repository-format docker --description "CrowdTrust backend images, one per merge to main" --quiet
fi
gcloud artifacts repositories set-cleanup-policies "$ARTIFACT_REPOSITORY" --location "$GCP_REGION" \
  --policy "$INFRA_DIR/cleanup-policy.json" --no-dry-run --quiet

# 4.2.5: the database FIRESTORE_DATABASE names. Only (default) is created here; a database with
# another id is the one a restore wrote (infra/restore.sh), so after a restore this script, run
# again with the new id in config/prod.env, gives the new database its recovery setting and its
# schedule, which a restore does not carry over (C.8).
say "Firestore: the database $FIRESTORE_DATABASE in $GCP_REGION; daily backups kept 14 days; point-in-time recovery (4.2.5)"
if gcloud firestore databases describe --database "$FIRESTORE_DATABASE" >/dev/null 2>&1; then
  echo "$FIRESTORE_DATABASE exists"
elif [ "$FIRESTORE_DATABASE" = "(default)" ]; then
  gcloud firestore databases create --location "$GCP_REGION" --type firestore-native --quiet
else
  echo "There is no database $FIRESTORE_DATABASE. A database other than (default) is made by a restore:" >&2
  echo "infra/restore.sh (docs/runbook.md, \"Restoring the database\"). Nothing below was run." >&2
  exit 1
fi
# A database just created refuses a change to its settings for a moment (the first run on a new
# project stopped here), so the two changes wait until it has settled (lib.sh).
once_settled gcloud firestore databases update --database "$FIRESTORE_DATABASE" --enable-pitr --quiet >/dev/null
if [ -z "$(gcloud firestore backups schedules list --database "$FIRESTORE_DATABASE" --format 'value(name)')" ]; then
  once_settled gcloud firestore backups schedules create --database "$FIRESTORE_DATABASE" --recurrence daily --retention 14d --quiet
fi

if [ -n "${MODEL_BUCKET:-}" ]; then
  say "The model weights' bucket $MODEL_BUCKET: private, a US region (4.1.4), read by CD at build time"
  if ! gcloud storage buckets describe "$MODEL_BUCKET" >/dev/null 2>&1; then
    gcloud storage buckets create "$MODEL_BUCKET" --location us-central1 \
      --uniform-bucket-level-access --public-access-prevention
  fi
fi

# 4.1.7, C.2: the request logs hold client addresses. The default bucket is in global and a bucket
# cannot change location, so the _Default sink writes to a bucket of the project's region, kept 30
# days (NFR-PR-2), not extended. Before any deployment: a sink changes only what is written after it.
say "Cloud Logging: the bucket $LOG_BUCKET in $GCP_REGION, kept 30 days, and the _Default sink to it (4.1.7, C.2)"
if gcloud logging buckets describe "$LOG_BUCKET" --location "$GCP_REGION" >/dev/null 2>&1; then
  gcloud logging buckets update "$LOG_BUCKET" --location "$GCP_REGION" --retention-days 30 --quiet >/dev/null
  echo "$LOG_BUCKET exists: retention 30 days"
else
  gcloud logging buckets create "$LOG_BUCKET" --location "$GCP_REGION" --retention-days 30 \
    --description "CrowdTrust: every log the _Default sink routes, request logs included" --quiet >/dev/null
  echo "$LOG_BUCKET created in $GCP_REGION, retention 30 days"
fi
# The filter is the _Default sink's own: everything but the audit logs that go to _Required.
default_filter='NOT LOG_ID("cloudaudit.googleapis.com/activity")'
default_filter+=' AND NOT LOG_ID("externalaudit.googleapis.com/activity")'
default_filter+=' AND NOT LOG_ID("cloudaudit.googleapis.com/system_event")'
default_filter+=' AND NOT LOG_ID("externalaudit.googleapis.com/system_event")'
default_filter+=' AND NOT LOG_ID("cloudaudit.googleapis.com/access_transparency")'
default_filter+=' AND NOT LOG_ID("externalaudit.googleapis.com/access_transparency")'
gcloud logging sinks update _Default \
  "logging.googleapis.com/projects/$GCP_PROJECT_ID/locations/$GCP_REGION/buckets/$LOG_BUCKET" \
  --log-filter "$default_filter" --quiet >/dev/null
echo "_Default -> $LOG_BUCKET"

say "Service accounts (infra/config.py names them)"
ensure_service_account crowdtrust-api "CrowdTrust API: the public Cloud Run service"
ensure_service_account crowdtrust-jobs "CrowdTrust jobs: the internal Cloud Run service"
ensure_service_account crowdtrust-scheduler "CrowdTrust scheduler: Cloud Scheduler's OIDC tokens"
ensure_service_account crowdtrust-deploy "CrowdTrust CD: GitHub Actions on main"
ensure_service_account crowdtrust-preview "CrowdTrust previews: GitHub Actions on pull requests"

# C.2: administrative operations are run under a person's own account and kept in the audit log.
# The policy is read, merged by infra/audit_logs.py and written back only when the merge changed it;
# its etag makes the write fail if someone changed the policy in between (run the script again).
# After the accounts are made, because the two services' accounts are the ones exempted.
say "Data Access audit logs: Firestore (the two services exempted) and Secret Manager (C.2)"
policy="$(mktemp)"
merged="$(mktemp)"
trap 'rm -f "$policy" "$merged"' EXIT
gcloud projects get-iam-policy "$GCP_PROJECT_ID" --format json > "$policy"
outcome="$("$PYTHON" "$INFRA_DIR/audit_logs.py" "$policy" "$merged" \
  "serviceAccount:$RUN_SERVICE_ACCOUNT" "serviceAccount:$JOBS_SERVICE_ACCOUNT" | tr -d '\r')"
if [ "$outcome" = changed ]; then
  gcloud projects set-iam-policy "$GCP_PROJECT_ID" "$merged" --quiet >/dev/null
  echo "Data Access audit logs on"
else
  echo "Data Access audit logs already on"
fi

say "The public service: Firestore, Firebase accounts (DELETE /me) and logs; its one secret comes with 02-secrets.sh"
grant_project_role "serviceAccount:$RUN_SERVICE_ACCOUNT" roles/datastore.user
grant_project_role "serviceAccount:$RUN_SERVICE_ACCOUNT" roles/firebaseauth.admin
grant_project_role "serviceAccount:$RUN_SERVICE_ACCOUNT" roles/logging.logWriter

say "The internal service (C.2): Firestore and logs; its three secrets come with 02-secrets.sh"
grant_project_role "serviceAccount:$JOBS_SERVICE_ACCOUNT" roles/datastore.user
grant_project_role "serviceAccount:$JOBS_SERVICE_ACCOUNT" roles/logging.logWriter

say "CD: revisions, images and their scan results, the database's rules, indexes and TTL, the website"
grant_project_role "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" roles/run.admin
grant_project_role "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" roles/artifactregistry.writer
# The image's scan result, read before any revision is deployed (4.3, appendix D).
grant_project_role "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" roles/containeranalysis.occurrences.viewer
grant_project_role "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" roles/datastore.indexAdmin
grant_project_role "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" roles/firebaserules.admin
grant_project_role "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" roles/firebasehosting.admin
grant_project_role "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" roles/firebase.viewer
grant_project_role "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" roles/serviceusage.serviceUsageConsumer
# A revision runs as its service's account, so the deployer must be allowed to act as both.
for account in "$RUN_SERVICE_ACCOUNT" "$JOBS_SERVICE_ACCOUNT"; do
  gcloud iam service-accounts add-iam-policy-binding "$account" \
    --member "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" --role roles/iam.serviceAccountUser --quiet >/dev/null
  echo "roles/iam.serviceAccountUser on $account -> $DEPLOY_SERVICE_ACCOUNT"
done
if [ -n "${MODEL_BUCKET:-}" ]; then
  gcloud storage buckets add-iam-policy-binding "$MODEL_BUCKET" \
    --member "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" --role roles/storage.objectViewer >/dev/null
  echo "roles/storage.objectViewer on $MODEL_BUCKET -> $DEPLOY_SERVICE_ACCOUNT"
fi

say "Previews: Hosting channels only"
grant_project_role "serviceAccount:$PREVIEW_SERVICE_ACCOUNT" roles/firebasehosting.admin
grant_project_role "serviceAccount:$PREVIEW_SERVICE_ACCOUNT" roles/firebase.viewer
grant_project_role "serviceAccount:$PREVIEW_SERVICE_ACCOUNT" roles/serviceusage.serviceUsageConsumer

say "Done. Next: infra/02-secrets.sh"
