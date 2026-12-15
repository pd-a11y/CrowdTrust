#!/usr/bin/env bash
# Once per project: the three secrets of system design 4.1.7, as empty containers in Secret Manager,
# each readable by the service that needs it (the public service one, the internal one all three)
# and listable (not readable) by CD. The values are added by an admin from
# a POSIX shell, without a line end, and never pass through the repository (NFR-SC-2, NFR-SC-6):
#
#   printf '%s' "$VALUE" | gcloud secrets versions add factcheck-api-key --data-file=- --project <id>
#
# Safe to run again.

source "$(dirname "$0")/lib.sh"

say "The three secrets"
for name in chain-private-key chain-rpc-url factcheck-api-key; do
  if gcloud secrets describe "$name" >/dev/null 2>&1; then
    echo "$name exists"
  else
    gcloud secrets create "$name" --replication-policy automatic --quiet
  fi
  gcloud secrets add-iam-policy-binding "$name" --member "serviceAccount:$DEPLOY_SERVICE_ACCOUNT" \
    --role roles/secretmanager.viewer --quiet >/dev/null
done
# A project set up before also holds the key the posts' pseudonyms were once derived from, which
# no service reads now: a pseudonym is random (4.1.8.5). The script leaves it to a person to delete,
# once neither service is given it any more (each service's next deployment drops it).
if gcloud secrets describe audit-hmac-key >/dev/null 2>&1; then
  echo "audit-hmac-key exists, read by no service now; once both services run a revision without it: gcloud secrets delete audit-hmac-key --project $GCP_PROJECT_ID"
fi

# 4.1.7: each service reads only what it needs, by least privilege. The public service reads the
# fact-check key; the internal one all three. The signing key and the RPC URL are the internal
# service's alone, so they never sit in the process that faces the internet.
accessor() { # secret, service account
  gcloud secrets add-iam-policy-binding "$1" --member "serviceAccount:$2" \
    --role roles/secretmanager.secretAccessor --quiet >/dev/null
  echo "$1: readable by $2"
}

say "Who reads which secret"
accessor factcheck-api-key "$RUN_SERVICE_ACCOUNT"
for name in chain-private-key chain-rpc-url factcheck-api-key; do
  accessor "$name" "$JOBS_SERVICE_ACCOUNT"
done
# An earlier version of this script let the public service read the two chain secrets too: take
# them away from it. A binding that is not there is not an error.
for name in chain-private-key chain-rpc-url; do
  if gcloud secrets remove-iam-policy-binding "$name" --member "serviceAccount:$RUN_SERVICE_ACCOUNT" \
      --role roles/secretmanager.secretAccessor --quiet >/dev/null 2>&1; then
    echo "$name: no longer readable by $RUN_SERVICE_ACCOUNT"
  else
    echo "$name: not readable by $RUN_SERVICE_ACCOUNT"
  fi
done

cat <<EOF

Add each value once, from a POSIX shell (Git Bash on Windows: PowerShell adds a line end to what
it pipes to a program), with no line end; the services drop white space at both ends of a value
in any case. With the value in VALUE (read -rs VALUE keeps it off the screen and the history):

  printf '%s' "\$VALUE" | gcloud secrets versions add <secret> --data-file=- --project $GCP_PROJECT_ID

  chain-private-key  the internal service's Sepolia signing key, 0x + 64 hex, from a wallet with
                     test ETH; its address is the contract's recorder (docs/chain/README.md)
  chain-rpc-url      the JSON-RPC URL of the Sepolia provider, which embeds the provider's key
  factcheck-api-key  the Google Fact Check Tools API key, restricted to that API

The services start without any of them: no RPC URL means nothing is sent to the chain, and the
fact-check lookup is a stub until its module arrives. CD binds a secret only once it has a version.
EOF
