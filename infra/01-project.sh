#!/usr/bin/env bash
# Once per project (system design 4.1.9): the APIs, the image repository with its cleanup policy,
# the database with its backups, the bucket of the model weights, and the five service accounts
# with their roles. Safe to run again: every step finds what exists.
#
#   infra/01-project.sh
#
# Before it: the project was created in the Firebase console (so Hosting and Authentication are
# on), billing is linked, config/prod.env names it, and `gcloud auth login` was done by an owner.
# After it: infra/02-secrets.sh, infra/03-github.sh, infra/04-scheduler.sh.

source "$(dirname "$0")/lib.sh"

say "APIs"
gcloud services enable \
  run.googleapis.com artifactregistry.googleapis.com firestore.googleapis.com \
  secretmanager.googleapis.com cloudscheduler.googleapis.com \
  iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  cloudresourcemanager.googleapis.com serviceusage.googleapis.com \
  logging.googleapis.com monitoring.googleapis.com storage.googleapis.com \
  firebase.googleapis.com firebaserules.googleapis.com firebasehosting.googleapis.com \
  identitytoolkit.googleapis.com --quiet

say "Artifact Registry: $ARTIFACT_REPOSITORY in $GCP_REGION, keeping the five newest images (4.1.9)"
if ! gcloud artifacts repositories describe "$ARTIFACT_REPOSITORY" --location "$GCP_REGION" >/dev/null 2>&1; then
  gcloud artifacts repositories create "$ARTIFACT_REPOSITORY" --location "$GCP_REGION" \
    --repository-format docker --description "CrowdTrust backend images, one per merge to main" --quiet
fi
gcloud artifacts repositories set-cleanup-policies "$ARTIFACT_REPOSITORY" --location "$GCP_REGION" \
  --policy "$INFRA_DIR/cleanup-policy.json" --no-dry-run --quiet

say "Firestore: the default database in $GCP_REGION; daily backups kept 14 days; point-in-time recovery (4.2.5)"
if ! gcloud firestore databases describe --database '(default)' >/dev/null 2>&1; then
  gcloud firestore databases create --location "$GCP_REGION" --type firestore-native --quiet
fi
gcloud firestore databases update --database '(default)' --enable-pitr --quiet >/dev/null
if [ -z "$(gcloud firestore backups schedules list --database '(default)' --format 'value(name)')" ]; then
  gcloud firestore backups schedules create --database '(default)' --recurrence daily --retention 14d --quiet
fi

if [ -n "${MODEL_BUCKET:-}" ]; then
  say "The model weights' bucket $MODEL_BUCKET: private, a US region (4.1.4), read by CD at build time"
  if ! gcloud storage buckets describe "$MODEL_BUCKET" >/dev/null 2>&1; then
    gcloud storage buckets create "$MODEL_BUCKET" --location us-central1 \
      --uniform-bucket-level-access --public-access-prevention
  fi
fi

say "Service accounts (infra/config.py names them)"
ensure_service_account crowdtrust-api "CrowdTrust API: the public Cloud Run service"
ensure_service_account crowdtrust-jobs "CrowdTrust jobs: the internal Cloud Run service"
ensure_service_account crowdtrust-scheduler "CrowdTrust scheduler: Cloud Scheduler's OIDC tokens"
ensure_service_account crowdtrust-deploy "CrowdTrust CD: GitHub Actions on main"
ensure_service_account crowdtrust-preview "CrowdTrust previews: GitHub Actions on pull requests"

say "The public service: Firestore, Firebase accounts (DELETE /me) and logs; its two secrets come with 02-secrets.sh"
grant_project_role "serviceAccount:$RUN_SERVICE_ACCOUNT" roles/datastore.user
grant_project_role "serviceAccount:$RUN_SERVICE_ACCOUNT" roles/firebaseauth.admin
grant_project_role "serviceAccount:$RUN_SERVICE_ACCOUNT" roles/logging.logWriter

say "The internal service (C.2): Firestore and logs; its four secrets come with 02-secrets.sh"
grant_project_role "serviceAccount:$JOBS_SERVICE_ACCOUNT" roles/datastore.user
grant_project_role "serviceAccount:$JOBS_SERVICE_ACCOUNT" roles/logging.logWriter

say "CD: revisions, images, the database's rules, indexes and TTL, the website"
grant_project_role "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" roles/run.admin
grant_project_role "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" roles/artifactregistry.writer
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
