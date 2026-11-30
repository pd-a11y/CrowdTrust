#!/usr/bin/env bash
# The monitoring of system design 4.2.5, table 4.10: the log-based metrics, the alert policies that
# watch them and Cloud Run's and Firestore's own metrics, the email channels they notify, the
# uptime check of GET /health and the monthly budget. infra/monitoring.py holds the table and
# prints every resource; this script creates or updates them. Safe to run again: a metric or a
# policy that exists is updated from its file, one that does not is created; nothing is deleted.
#
#   infra/06-monitoring.sh channels <email> [<email> ...]  # a channel per address that has none
#   infra/06-monitoring.sh apply                           # the metrics, then the policies
#   infra/06-monitoring.sh uptime                          # the uptime check and its policy
#   infra/06-monitoring.sh budget <billing account id> <amount> <currency>
#   infra/06-monitoring.sh user-test on|off                # the two alerts of the user test only
#
# Order: after the first deployment and infra/04-scheduler.sh (docs/setup/deployment.md), first
# `channels`, then `apply`, `uptime` and `budget`. Every policy notifies every notification channel
# of the project: the email channels made here, and the channel the Google Cloud console's mobile
# app makes for itself once it is signed in to the project. The budget notifies the email channels
# only, and the first five of them: a budget takes no other kind of channel and no more. A policy
# file replaces the whole policy, so run `apply` and `uptime` again after a channel is added. The
# addresses and the billing account are arguments, never in the repository.
#
# The first `apply` on a project can stop at a policy with "Cannot find metric(s) that match
# type": alerting can take up to ten minutes to know a log-based metric that was just made. Wait
# ten minutes and run `apply` again; it updates the metrics and creates the policies still missing.
#
# No failure goes on silently, which takes three habits in this file (bash 4.4 or newer):
# - `inherit_errexit`: a command substitution stops at a failing command, as the script does.
# - What infra/monitoring.py prints is written to a file by a plain command and read from there
#   (list_of). `mapfile < <(...)` would read it too, but bash never reports that a process
#   substitution failed, and an empty list would look like nothing to do.
# - A command substitution is assigned to a variable before it is used: inside another command's
#   argument its failure is not reported either.
#
# What the documentation does not settle (docs/setup/deployment.md lists what to confirm):
# - `gcloud logging metrics describe` failing for a missing metric is not documented, nor what
#   `create` does when the metric exists; the branch on describe's exit status is the check.
# - `metrics update --config-from-file` is documented for YAML; the JSON file is also YAML.
# - Policies and uptime checks are found by display name; the --filter forms on displayName are
#   inferred from the documented field names, not shown on the reference pages.
# - The budget is found in the JSON of the account's budgets by its display name and its project
#   (infra/monitoring.py project-budgets). The fields it reads, displayName and
#   budgetFilter.projects, are the Budget API's; the reference page of `budgets list` shows none.
# - Notification channels exist only in the beta command group.

source "$(dirname "$0")/lib.sh"
shopt -s inherit_errexit # bash 4.4 or newer; an older bash does not know it and stops here

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

monitoring() { # infra/monitoring.py; Python on Windows ends its lines with CR LF
  "$PYTHON" "$INFRA_DIR/monitoring.py" "$@" | tr -d '\r'
}

# The lines a command of infra/monitoring.py prints, in $work/list for `mapfile`. Stops when the
# command fails, and when it prints nothing: every list this script asks for has an entry.
list_of() { # the command of infra/monitoring.py
  monitoring "$@" > "$work/list"
  if [ ! -s "$work/list" ]; then
    echo "infra/monitoring.py $* printed nothing." >&2
    exit 1
  fi
}

usage() {
  echo "usage: infra/06-monitoring.sh channels <email>... | apply | uptime |" >&2
  echo "       budget <billing account id> <amount> <currency> | user-test on|off" >&2
  exit 2
}

# Notification channels exist only in the beta command group, and an SDK without its beta component
# asks whether to install it in the middle of the command substitution that lists them. So every
# command that reaches the channels looks first, and stops with the command to install it. An SDK
# installed by a package manager has no component manager: the look itself fails then, and the
# script goes on.
beta_or_stop() {
  local found
  if found="$(gcloud components list --only-local-state --filter="id=beta" --format="value(id)" \
      2>/dev/null | tr -d '\r')"; then
    if [ "$found" != beta ]; then
      echo "The gcloud SDK here has no beta component, which notification channels need. Install" >&2
      echo "it, then run the same command again:" >&2
      echo "  gcloud components install beta" >&2
      exit 1
    fi
  fi
}

project_channels() { # an optional --filter: the project's notification channels, comma-separated
  gcloud beta monitoring channels list "$@" --format='value(name)' | tr -d '\r' | paste -sd, -
}

channels_or_stop() { # the project's channels; stops when there is none
  local found
  found="$(project_channels)"
  if [ -z "$found" ]; then
    echo "No notification channel yet: run infra/06-monitoring.sh channels <email> first." >&2
    exit 1
  fi
  printf '%s' "$found"
}

add_channels() { # email addresses
  local address found
  [ $# -ge 1 ] || usage
  beta_or_stop
  for address in "$@"; do
    found="$(gcloud beta monitoring channels list \
      --filter="type=\"email\" AND labels.email_address=\"$address\"" --format='value(name)' |
      tr -d '\r')"
    if [ -n "$found" ]; then
      echo "$address: has a channel"
    else
      gcloud beta monitoring channels create --type=email --display-name="CrowdTrust: $address" \
        --channel-labels="email_address=$address" --quiet >/dev/null
      echo "$address: channel created"
    fi
  done
  echo "Run infra/06-monitoring.sh apply (and uptime) again, so every policy notifies it."
}

apply_metrics() {
  local name file names
  list_of metrics
  mapfile -t names < "$work/list"
  for name in "${names[@]}"; do
    file="$work/$name.json"
    monitoring metric "$name" > "$file"
    if gcloud logging metrics describe "$name" >/dev/null 2>&1; then
      gcloud logging metrics update "$name" --config-from-file="$file" --quiet >/dev/null
      echo "$name: updated"
    else
      gcloud logging metrics create "$name" --config-from-file="$file" --quiet >/dev/null
      echo "$name: created"
    fi
  done
}

# The one thing a list found under a display name: its full name, or nothing when there is none.
# Between two of one name the script cannot choose, so it stops.
one_or_none() { # what it is, its display name, the names found (a line each)
  if [ "$(grep -c . <<< "$3" || true)" -gt 1 ]; then
    echo "More than one $1 is named \"$2\": delete the extra ones in the console." >&2
    exit 1
  fi
  printf '%s' "$3"
}

policy_id() { # display name: the policy's full name, empty when there is none
  local found
  found="$(gcloud monitoring policies list --filter="displayName=\"$1\"" --format='value(name)' |
    tr -d '\r')"
  one_or_none policy "$1" "$found"
}

uptime_check() { # display name: the uptime check's full name, empty when there is none
  local found
  found="$(gcloud monitoring uptime list-configs --filter="displayName=\"$1\"" \
    --format='value(name)' | tr -d '\r')"
  one_or_none "uptime check" "$1" "$found"
}

# The two policies `user-test on|off` switches, as infra/monitoring.py prints them (KEY DISPLAY
# NAME). Read by a plain command before any `if` asks about them: bash ignores a failure inside
# the condition of an `if`.
user_test_policies=""
read_user_test_policies() {
  list_of user-test
  user_test_policies="$(cat "$work/list")"
}

is_user_test() { # key: one of the two policies (read_user_test_policies comes first)
  grep -q "^$1 " <<< "$user_test_policies"
}

current_state() { # policy's full name: true or false
  local state
  state="$(gcloud monitoring policies describe "$1" --format='value(enabled)' | tr -d '\r')"
  if [ "${state,,}" = true ]; then echo true; else echo false; fi
}

apply_policy() { # key, display name, channels, more options of `monitoring.py policy`
  local key=$1 display=$2 channels=$3 id file state
  shift 3
  file="$work/$key.json"
  id="$(policy_id "$display")"
  if [ -z "$id" ]; then
    monitoring policy "$key" --channels "$channels" "$@" > "$file"
    if ! gcloud monitoring policies create --policy-from-file="$file" --quiet >/dev/null; then
      echo "$display: not created. If the error is \"Cannot find metric(s) that match type\"," >&2
      echo "alerting does not know the policy's log-based metric yet, which can take ten" >&2
      echo "minutes after the metric is made: wait ten minutes and run the same command again." >&2
      exit 1
    fi
    echo "$display: created"
    return
  fi
  # A user-test policy keeps the state `user-test on|off` gave it; the file replaces the rest.
  # The state goes into a variable first: read inside the argument, a failed describe would go
  # unnoticed and the policy would be written switched off.
  if is_user_test "$key"; then
    state="$(current_state "$id")"
    set -- "$@" --enabled "$state"
  fi
  monitoring policy "$key" --channels "$channels" "$@" > "$file"
  gcloud monitoring policies update "$id" --policy-from-file="$file" --quiet >/dev/null
  echo "$display: updated"
}

apply_policies() { # the channels every policy notifies
  local channels=$1 line key display lines
  read_user_test_policies
  list_of policies
  mapfile -t lines < "$work/list"
  for line in "${lines[@]}"; do
    read -r key display <<< "$line"
    apply_policy "$key" "$display" "$channels"
  done
}

uptime() { # the uptime check of GET /health, created once, and its policy
  local name found args channels display
  channels="$(channels_or_stop)"
  read_user_test_policies
  name="$(monitoring uptime-name)"
  found="$(uptime_check "$name")"
  if [ -z "$found" ]; then
    list_of uptime-args
    mapfile -t args < "$work/list"
    # Git Bash on Windows rewrites an argument that looks like a POSIX path for a Windows program;
    # --path=/health is the check's URL path, not a file, so it is excluded from that.
    MSYS2_ARG_CONV_EXCL="--path=" gcloud monitoring uptime create "$name" "${args[@]}" \
      --quiet >/dev/null
    echo "$name: created"
    # The policy names the check by its id: without it, the policy would watch nothing.
    found="$(uptime_check "$name")"
    if [ -z "$found" ]; then
      echo "$name: created, but \`uptime list-configs\` does not show it under that name, so" >&2
      echo "its policy was not made. Look for it in the console (Monitoring, Uptime checks) and" >&2
      echo "run \`uptime\` again in a minute. If it is there and this happens again, the" >&2
      echo "--filter on displayName finds nothing (docs/setup/deployment.md, step 9), and each" >&2
      echo "further run would add one more check." >&2
      exit 1
    fi
  else
    echo "$name: exists"
  fi
  display="$(sed -n 's/^availability //p' <<< "$user_test_policies")"
  # The check's id is the last part of its name, projects/P/uptimeCheckConfigs/ID.
  apply_policy availability "$display" "$channels" --check-id "${found##*/}"
}

budget() { # billing account id, amount, currency
  local account=$1 amount=$2 currency=$3 name found rules channels
  if ! [[ "$amount" =~ ^[0-9]+(\.[0-9]+)?$ && "$currency" =~ ^[A-Z]{3}$ ]]; then
    echo "The amount is a number, the currency three capital letters (for example 10 USD)." >&2
    exit 2
  fi
  gcloud services enable billingbudgets.googleapis.com --quiet
  name="$(monitoring budget-name)"
  # The account's budgets, of which infra/monitoring.py names this project's. The display name
  # alone would not tell: it is the same in every project, and a throwaway project paid by the
  # same account (docs/decommissioning.md) can have a budget of that name too.
  gcloud billing budgets list --billing-account="$account" --format=json > "$work/budgets.json"
  found="$(monitoring project-budgets < "$work/budgets.json")"
  if [ -n "$found" ]; then
    echo "$name: exists; change its amount in the console (Billing, Budgets & alerts)"
    return
  fi
  # A budget takes email channels only, and at most five; the billing account's administrators
  # get its email too. It is made once, so it is not made without a channel.
  beta_or_stop
  channels="$(project_channels --filter='type="email"' | cut -d, -f1-5)"
  if [ -z "$channels" ]; then
    echo "No email channel yet: run infra/06-monitoring.sh channels <email> first." >&2
    exit 1
  fi
  list_of budget-args
  mapfile -t rules < "$work/list"
  gcloud billing budgets create --billing-account="$account" --display-name="$name" \
    --budget-amount="$amount$currency" --calendar-period=month \
    --filter-projects="projects/$GCP_PROJECT_ID" "${rules[@]}" \
    --notifications-rule-monitoring-notification-channels="$channels" \
    --quiet >/dev/null
  echo "$name: created, $amount $currency a month"
}

user_test() { # on or off: the two policies table 4.10 limits to the user test
  local flag line key display id lines missing=0
  case "${1:-}" in
    on) flag=--enabled ;;
    off) flag=--no-enabled ;;
    *) usage ;;
  esac
  read_user_test_policies
  mapfile -t lines <<< "$user_test_policies"
  for line in "${lines[@]}"; do
    read -r key display <<< "$line"
    id="$(policy_id "$display")"
    if [ -z "$id" ]; then
      echo "$display: not created yet (apply, or uptime for the availability policy)" >&2
      missing=1
      continue
    fi
    gcloud monitoring policies update "$id" "$flag" --quiet >/dev/null
    echo "$display: $1"
  done
  return "$missing"
}

case "${1:-}" in
  channels)
    shift
    say "Email channels in $GCP_PROJECT_ID"
    add_channels "$@"
    ;;
  apply)
    # The channels first: without one, nothing is created.
    beta_or_stop
    channels="$(channels_or_stop)"
    say "Log-based metrics of table 4.10"
    apply_metrics
    say "Alert policies of table 4.10"
    apply_policies "$channels"
    ;;
  uptime)
    beta_or_stop
    say "The uptime check of GET /health and its policy (off until the user test)"
    uptime
    ;;
  budget)
    [ $# -eq 4 ] || usage
    say "The monthly budget of $GCP_PROJECT_ID"
    budget "$2" "$3" "$4"
    ;;
  user-test)
    say "The alerts of the user test: $GCP_PROJECT_ID"
    user_test "${2:-}"
    ;;
  *)
    usage
    ;;
esac
