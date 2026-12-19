#!/usr/bin/env bash
# A restore of the whole database into a NEW database (system design 4.2.5, C.8), in maintenance
# mode. A restore always takes the whole database to one moment: the post documents and their
# history are written by the same transaction (I1), so one collection alone would break it.
#
#   infra/restore.sh backups                                  # the backups there are
#   infra/restore.sh from-backup <backup> <new database id>   # a daily backup (kept 14 days)
#   infra/restore.sh to-minute <YYYY-MM-DDTHH:MM> <new id>    # point-in-time recovery, UTC
#
# <backup> is a backup's name as `backups` lists it, or only its last part (the id).
# `to-minute` clones the database in use as it was at that whole minute: it loses less than the
# last backup. The minute is within the last 7 days and not before the database's earliest version
# (`gcloud firestore databases describe` shows earliestVersionTime): a database that was itself
# restored keeps nothing from before its restore, and earlier minutes are in the old database.
# The new id: 4 to 63 lowercase letters, digits and hyphens, starting with a letter, ending with a
# letter or a digit and not shaped like a UUID; never the id in use, and the database must not
# exist yet.
#
# Both refuse unless maintenance mode is on (infra/maintenance.sh on): the revision that serves
# each of the two services must carry MAINTENANCE_MODE=true. From then until the restore's own
# pull request is merged, nothing else is merged to main: a merge deploys the value in
# config/prod.env, which stays false, and would reopen the routes on the old database.
#
# After the command the script waits for the operation, asking every RESTORE_POLL_S seconds (30)
# for at most RESTORE_WAIT_S seconds (3600). The documentation gives no `wait` for these operations
# and no duration, and does not say whether the command itself returns before the restore is done;
# asking copes with both.
#
# It changes nothing but the new database and never deletes one. Then it prints the steps that
# remain, each a person's decision (docs/runbook.md, "Restoring the database").
#
# The command forms of `databases restore`, `databases clone`, `backups list` and `operations
# describe` follow Google's gcloud reference pages, and so does the operation's field `done` (the
# page of `operations list` filters on it). What the two commands print is not shown there, and
# none of it has been run on a real project.

source "$(dirname "$0")/lib.sh"

SERVICES=("$CLOUD_RUN_SERVICE" "$CLOUD_RUN_JOBS_SERVICE")
POLL_S="${RESTORE_POLL_S:-30}"
WAIT_S="${RESTORE_WAIT_S:-3600}"

usage() {
  echo "usage: infra/restore.sh backups" >&2
  echo "       infra/restore.sh from-backup <backup> <new database id>" >&2
  echo "       infra/restore.sh to-minute <YYYY-MM-DDTHH:MM> <new database id>" >&2
  exit 2
}

in_maintenance() { # service: its serving revision carries MAINTENANCE_MODE=true
  # The setting is read from the service's template. The template is the revision that serves
  # only when all traffic follows the latest revision AND the revision last made from the
  # template is ready: a maintenance revision that failed to start leaves the template at true
  # while the revision before it goes on serving.
  gcloud run services describe "$1" --region "$GCP_REGION" --format json | "$PYTHON" -c '
import json, sys
service = json.load(sys.stdin)
spec, status = service["spec"], service.get("status") or {}
traffic = spec.get("traffic") or []
follows_latest = any(t.get("latestRevision") and t.get("percent") == 100 for t in traffic)
created = status.get("latestCreatedRevisionName")
ready = bool(created) and created == status.get("latestReadyRevisionName")
containers = spec["template"]["spec"]["containers"]
env = {e.get("name"): e.get("value") for c in containers for e in c.get("env") or []}
sys.exit(0 if follows_latest and ready and env.get("MAINTENANCE_MODE") == "true" else 1)'
}

require_maintenance() { # stops unless both services are in maintenance mode
  local service refused=0
  for service in "${SERVICES[@]}"; do
    if ! in_maintenance "$service"; then
      echo "$service: not in maintenance mode." >&2
      refused=1
    fi
  done
  if [ "$refused" = 1 ]; then
    echo "Nothing was restored. Turn maintenance mode on first: infra/maintenance.sh on" >&2
    exit 1
  fi
}

require_new_destination() { # database id: never the one in use, and an id Firestore accepts
  if [ "$1" = "$FIRESTORE_DATABASE" ]; then
    echo "$1 is the database in use: a restore writes a new database (4.2.5). Nothing was restored." >&2
    exit 1
  fi
  # Firestore's rules for a database id, checked here so that a wrong id stops the script before
  # the restore and not after maintenance mode has been on for nothing. The server has the last
  # word on what resembles a UUID.
  if ! [[ "$1" =~ ^[a-z][a-z0-9-]{2,61}[a-z0-9]$ ]] ||
    [[ "$1" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]]; then
    echo "$1: not a database id (4 to 63 lowercase letters, digits and hyphens, starting with a" >&2
    echo "letter, ending with a letter or a digit, not shaped like a UUID). Nothing was restored." >&2
    exit 2
  fi
}

backup_name() { # a backup's full name, from the full name or from its id
  case "$1" in
    projects/*) echo "$1" ;;
    *) echo "projects/$GCP_PROJECT_ID/locations/$GCP_REGION/backups/$1" ;;
  esac
}

operation_of() { # database id, the command's output: the operation that writes the database
  if [ -n "$2" ]; then
    echo "$2"
  else
    # The command printed no operation: the first one the new database lists. At this moment the
    # database has no other operation, since the restore is what creates it.
    gcloud firestore operations list --database "$1" --format 'value(name)' --limit 1
  fi
}

is_done() { # operation, database id: prints whether the operation is done, as gcloud prints it
  gcloud firestore operations describe "$1" --database "$2" --format 'value(done)' | tr -d '\r'
}

wait_for() { # operation, database id: until the operation is done, at most WAIT_S seconds
  local deadline=$((SECONDS + WAIT_S)) finished error
  while true; do
    # A question that fails (the network, a quota) counts as "not done yet": the wait goes on.
    finished="$(is_done "$1" "$2")" || finished=""
    if [ "$finished" = True ] || [ "$finished" = true ]; then
      break
    fi
    if [ "$SECONDS" -ge "$deadline" ]; then
      echo "The operation $1 is not done after $WAIT_S s. It may still be running; ask again with" >&2
      echo "  gcloud firestore operations describe $1 --database $2" >&2
      echo "and go on with the steps below (infra/restore.sh prints them) once it is done." >&2
      exit 1
    fi
    echo "not done yet; asking again in $POLL_S s"
    sleep "$POLL_S"
  done
  error="$(gcloud firestore operations describe "$1" --database "$2" --format 'value(error.message)' | tr -d '\r')"
  if [ -n "$error" ]; then
    echo "The operation $1 failed: $error" >&2
    exit 1
  fi
  echo "$2 is written."
}

next_steps() { # the new database id: what remains, in order; this script does none of it
  cat <<EOF

The database $1 is restored. Nothing else was changed: both services still use $FIRESTORE_DATABASE
and stay in maintenance. Until the pull request of step 6 is merged, merge nothing else to main: a
merge deploys MAINTENANCE_MODE=false from config/prod.env and reopens the routes on $FIRESTORE_DATABASE.
What remains, in order, each a decision (docs/runbook.md, "Restoring the database"):

 1. On a branch, in config/prod.env: FIRESTORE_DATABASE=$1. Leave MAINTENANCE_MODE=false there:
    CD's smoke test refuses a revision in maintenance, and the merge in step 6 is what reopens.
 2. The new database's point-in-time recovery and daily backups, with that file:
      infra/01-project.sh
 3. A new contract, since the restored database is older than the chain (4.2.5). The RPC URL and
    the signing key are pasted, neither shown nor kept in the shell's history:
      read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL
      read -rs CHAIN_PRIVATE_KEY && export CHAIN_PRIVATE_KEY
      python chain/deploy.py
      unset CHAIN_PRIVATE_KEY CHAIN_RPC_URL
    In the same config/prod.env, its address as CHAIN_CONTRACT_ADDRESS and its deployment block
    (the block of the transaction it prints, on the explorer) as CHAIN_FIRST_BLOCK.
    Its source is then verified on the explorer; docs/chain/README.md, "Deploying a contract",
    says how (step 4) and what to do if the script ends with an error (step 2).
 4. The lost entries, with that file (the contract in use until now: ${CHAIN_CONTRACT_ADDRESS:-<its address>};
    --since is the Malaysian day of the backup, or of the minute, restored to; --from-block
    is that contract's deployment block, which docs/chain/README.md records):
      read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL
      python tools/lost_entries.py --env config/prod.env \\
        --contract ${CHAIN_CONTRACT_ADDRESS:-<its address>} --from-block <its deployment block> \\
        --since <YYYY-MM-DD>
    A first list: until the daily job has closed the entries the backup holds open and anchored
    the days since the backup, it can hold more than the restore lost. Step 8 runs it again.
 5. The contracts' table in docs/chain/README.md: a row for the new contract, with its deployment
    block and "in use" as its last day, and the old row "replaced on" today; its first day, and
    the old row's last day, come with step 9. The root README.md's link to the contract and its
    check command name the new contract and its block.
 6. The pull request with the changes of steps 1, 3 and 5, in config/prod.env, docs/chain/README.md
    and README.md (tests/deploy/test_contract_in_use.py fails until the three agree). Its merge
    deploys the rules, the indexes and the TTL policies to $1
    (CD's step 4) and revisions that use it and the new contract: the routes reopen.
 7. The three jobs resumed: infra/maintenance.sh off
 8. Once the daily job has recorded a day's root on the new contract, the command of step 4
    again: its list is now the final one, of what the restore lost and the days it superseded.
    Then one post's record checked on each contract, a run each (4.2.5.4): the new one for
    yesterday, the old one for a day before the backup, whose root the restored database holds
    as the old contract does:
      python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> \\
        --contract <the new contract> --from-block <its deployment block> <post>
      python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> \\
        --contract <the old contract> --from-block <the old contract's deployment block> \\
        <post> --day <YYYY-MM-DD>
 9. The incident record: docs/incidents/YYYY-MM-DD-<slug>.md (docs/runbook.md, section 5), with
    the final list of step 8. Its pull request gives the table the new contract's first day, the
    day of its first DayRecorded event, and the old contract's last day, the day before it, in
    place of "replaced on".
EOF
}

restore_from_backup() { # backup, new database id
  local output
  require_new_destination "$2"
  require_maintenance
  say "Restoring the backup $(backup_name "$1") into the new database $2"
  output="$(gcloud firestore databases restore --source-backup "$(backup_name "$1")" \
    --destination-database "$2" --format 'value(name)' | tr -d '\r')"
  wait_for "$(operation_of "$2" "$output")" "$2"
  next_steps "$2"
}

restore_to_minute() { # YYYY-MM-DDTHH:MM (UTC), new database id
  local output
  if ! [[ "$1" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}$ ]]; then
    echo "$1: a whole minute in UTC, as YYYY-MM-DDTHH:MM" >&2
    exit 2
  fi
  require_new_destination "$2"
  require_maintenance
  say "Cloning $FIRESTORE_DATABASE as it was at $1 UTC into the new database $2"
  output="$(gcloud firestore databases clone \
    --source-database "projects/$GCP_PROJECT_ID/databases/$FIRESTORE_DATABASE" \
    --snapshot-time "$1:00Z" --destination-database "$2" --format 'value(name)' | tr -d '\r')"
  wait_for "$(operation_of "$2" "$output")" "$2"
  next_steps "$2"
}

case "${1:-}" in
  backups)
    gcloud firestore backups list --location "$GCP_REGION" --format 'table(name, database, state)'
    ;;
  from-backup)
    [ "$#" = 3 ] || usage
    restore_from_backup "$2" "$3"
    ;;
  to-minute)
    [ "$#" = 3 ] || usage
    restore_to_minute "$2" "$3"
    ;;
  *)
    usage
    ;;
esac
