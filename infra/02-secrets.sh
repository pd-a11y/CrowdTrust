#!/usr/bin/env bash
# Once per project: the four secrets of system design 4.1.7, as empty containers in Secret Manager,
# readable by the service and listable (not readable) by CD. The values are added by an admin from
# a shell and never pass through the repository (NFR-SC-2, NFR-SC-6):
#
#   printf '%s' "$VALUE" | gcloud secrets versions add audit-hmac-key --data-file=- --project <id>
#
# Safe to run again.

source "$(dirname "$0")/lib.sh"

say "The four secrets"
for name in audit-hmac-key chain-private-key chain-rpc-url factcheck-api-key; do
  if gcloud secrets describe "$name" >/dev/null 2>&1; then
    echo "$name exists"
  else
    gcloud secrets create "$name" --replication-policy automatic --quiet
  fi
  gcloud secrets add-iam-policy-binding "$name" --member "serviceAccount:$RUN_SERVICE_ACCOUNT" \
    --role roles/secretmanager.secretAccessor --quiet >/dev/null
  gcloud secrets add-iam-policy-binding "$name" --member "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" \
    --role roles/secretmanager.viewer --quiet >/dev/null
done

cat <<EOF

Add each value once, from a shell, as above:

  audit-hmac-key     the key behind the posts' pseudonyms (4.1.8); 32 random bytes:
                       python -c "import secrets; print(secrets.token_hex(32))"
                     needed before the first deployment; its loss or rotation changes every post_key
  chain-private-key  the service's Sepolia signing key, 0x + 64 hex, from a wallet with test ETH;
                     its address is the contract's recorder (docs/chain/README.md)
  chain-rpc-url      the JSON-RPC URL of the Sepolia provider, which embeds the provider's key
  factcheck-api-key  the Google Fact Check Tools API key, restricted to that API

The service starts without the last three: no RPC URL means nothing is sent to the chain, and the
fact-check lookup is a stub until its module arrives. CD binds a secret only once it has a version.
EOF
