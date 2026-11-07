#!/usr/bin/env bash
# Once per project: GitHub Actions' identity in Google Cloud, through workload identity federation
# (system design 4.1.9): a pool, a provider that accepts tokens for this repository only, and who may
# act as which service account. A workflow on main acts as the deployer; one on a pull request acts
# only as the preview account. No key is created anywhere (NFR-SC-2). Safe to run again.
#
#   infra/03-github.sh
#
# It prints the provider's name: put it in config/prod.env as GCP_WORKLOAD_IDENTITY_PROVIDER.

source "$(dirname "$0")/lib.sh"

say "The pool $WIF_POOL and the provider $WIF_PROVIDER for $GITHUB_REPOSITORY"
if ! gcloud iam workload-identity-pools describe "$WIF_POOL" --location global >/dev/null 2>&1; then
  gcloud iam workload-identity-pools create "$WIF_POOL" --location global --display-name "GitHub Actions" --quiet
fi
if ! gcloud iam workload-identity-pools providers describe "$WIF_PROVIDER" --location global \
  --workload-identity-pool "$WIF_POOL" >/dev/null 2>&1; then
  gcloud iam workload-identity-pools providers create-oidc "$WIF_PROVIDER" --location global \
    --workload-identity-pool "$WIF_POOL" --display-name "CrowdTrust repository" \
    --issuer-uri https://token.actions.githubusercontent.com \
    --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.repo_ref=assertion.repository+':'+assertion.ref" \
    --attribute-condition "assertion.repository == '$GITHUB_REPOSITORY'" --quiet
fi

PRINCIPALS="principalSet://iam.googleapis.com/projects/$GCP_PROJECT_NUMBER/locations/global/workloadIdentityPools/$WIF_POOL"

say "main may act as $DEPLOY_SERVICE_ACCOUNT"
gcloud iam service-accounts add-iam-policy-binding "$DEPLOY_SERVICE_ACCOUNT" --role roles/iam.workloadIdentityUser \
  --member "$PRINCIPALS/attribute.repo_ref/$GITHUB_REPOSITORY:refs/heads/main" --quiet >/dev/null
echo "attribute.repo_ref/$GITHUB_REPOSITORY:refs/heads/main -> $DEPLOY_SERVICE_ACCOUNT"

say "any ref of the repository may act as $PREVIEW_SERVICE_ACCOUNT"
gcloud iam service-accounts add-iam-policy-binding "$PREVIEW_SERVICE_ACCOUNT" --role roles/iam.workloadIdentityUser \
  --member "$PRINCIPALS/attribute.repository/$GITHUB_REPOSITORY" --quiet >/dev/null
echo "attribute.repository/$GITHUB_REPOSITORY -> $PREVIEW_SERVICE_ACCOUNT"

say "Put this line in config/prod.env"
echo "GCP_WORKLOAD_IDENTITY_PROVIDER=projects/$GCP_PROJECT_NUMBER/locations/global/workloadIdentityPools/$WIF_POOL/providers/$WIF_PROVIDER"
