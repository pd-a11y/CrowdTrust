"""The Data Access audit logs of system design 4.1.7 and appendix C.2, as a change to the project's
IAM policy: administrative operations are run under a person's own account and kept in the audit
log, for Firestore and for Secret Manager.

    python infra/audit_logs.py POLICY_IN POLICY_OUT EXEMPTED_MEMBER...

POLICY_IN is the JSON of `gcloud projects get-iam-policy --format json`. The merged policy is
written to POLICY_OUT, and the script prints `changed` or `unchanged`; infra/01-project.sh writes
the policy back with `gcloud projects set-iam-policy` only after `changed`.

What the merge adds:
- Firestore (configured as datastore.googleapis.com, which also covers firestore.googleapis.com):
  DATA_READ and DATA_WRITE, with the EXEMPTED_MEMBERs (the two services' accounts) exempted from
  both. The services' own reads and writes are their normal work and are in the application's log;
  in the audit log they would put an account id into every entry.
- Secret Manager (secretmanager.googleapis.com): DATA_READ and DATA_WRITE, nobody exempted.

For those two log types of those two services the exemptions are set, not added to: whoever
else was exempted is no longer, since the audit logs are for what a person does under a personal
account. Everything else stays as it was: every binding, every other audit config and log type,
the etag (which makes the write fail if the policy changed after it was read) and the version.
A second run changes nothing.
"""

import copy
import json
import pathlib
import sys

FIRESTORE = "datastore.googleapis.com"
SECRET_MANAGER = "secretmanager.googleapis.com"
LOG_TYPES = ("DATA_READ", "DATA_WRITE")


def wanted(exempted: list[str]) -> dict[str, list[str]]:
    """Each audited service -> the members exempted from its Data Access logs."""
    return {FIRESTORE: list(exempted), SECRET_MANAGER: []}


def service_config(policy: dict, service: str) -> dict:
    """The policy's audit config for a service, added empty when it has none."""
    configs = policy.setdefault("auditConfigs", [])
    for config in configs:
        if config.get("service") == service:
            return config
    config = {"service": service, "auditLogConfigs": []}
    configs.append(config)
    return config


def log_config(config: dict, log_type: str) -> dict:
    """The audit config's entry for a log type, added when it has none."""
    entries = config.setdefault("auditLogConfigs", [])
    for entry in entries:
        if entry.get("logType") == log_type:
            return entry
    entry = {"logType": log_type}
    entries.append(entry)
    return entry


def exempt(entry: dict, members: list[str]) -> None:
    """Sets the entry's exemptions to exactly these members, and to none when there are none.
    An entry that already exempts the same members, in any order, is left as it is."""
    if set(entry.get("exemptedMembers", [])) == set(members):
        return
    if members:
        entry["exemptedMembers"] = list(members)
    else:
        del entry["exemptedMembers"]


def merge(policy: dict, exempted: list[str]) -> dict:
    """A copy of the policy with the Data Access audit logs of both services turned on."""
    merged = copy.deepcopy(policy)
    for service, members in wanted(exempted).items():
        config = service_config(merged, service)
        for log_type in LOG_TYPES:
            exempt(log_config(config, log_type), members)
    return merged


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 2:
        sys.stderr.write(__doc__)
        return 2
    source, target, exempted = pathlib.Path(args[0]), pathlib.Path(args[1]), args[2:]
    policy = json.loads(source.read_text(encoding="utf-8"))
    merged = merge(policy, exempted)
    target.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write("changed\n" if merged != policy else "unchanged\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
