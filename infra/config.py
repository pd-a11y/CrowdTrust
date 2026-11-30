"""The production environment's names, derived from config/prod.env in one place (system design
4.1.9), so the CD workflow and the infra/ scripts agree on them.

    python infra/config.py check                  # only known keys and no secret
    python infra/config.py env                    # KEY=value lines of the derived names
    python infra/config.py runtime-yaml public    # a revision's environment, for --env-vars-file:
    python infra/config.py runtime-yaml internal  #   the public service's, or the internal one's
    python infra/config.py audit-contracts        # the nightly audit check's contracts, one a line
    python infra/config.py firestore-database     # names FIRESTORE_DATABASE in firebase.json
    python infra/config.py hosting-headers        # fill firebase.json's policy with the addresses

The file read is config/prod.env, or the one CROWDTRUST_ENV_FILE names when it is set: a copy for a
throwaway project, where the decommissioning list is rehearsed (C.8, docs/decommissioning.md)
without editing the production file.

One image runs as two Cloud Run services (figure 4.2, C.2): the public one (CLOUD_RUN_SERVICE,
SERVICE_ROLE=public) and the internal one (CLOUD_RUN_JOBS_SERVICE, SERVICE_ROLE=internal), each
with its own service account and only the secrets it needs (4.1.7). The service accounts, the
image, the services' URLs and the secrets' names follow from the project and the region; nothing
here is a secret.
"""

import json
import os
import pathlib
import re
import sys
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROD_ENV = ROOT / "config" / "prod.env"
FIREBASE_JSON = ROOT / "firebase.json"
# Names another env file in place of config/prod.env (infra/lib.sh reads the same variable).
ENV_FILE_VARIABLE = "CROWDTRUST_ENV_FILE"

# The four secrets of 4.1.7: the name in Secret Manager -> the variable the service reads.
SECRETS = {
    "audit-hmac-key": "AUDIT_HMAC_KEY",
    "chain-private-key": "CHAIN_PRIVATE_KEY",
    "chain-rpc-url": "CHAIN_RPC_URL",
    "factcheck-api-key": "FACTCHECK_API_KEY",
}
# 4.1.7: the public service reads the fact-check key and the HMAC key; the internal one all four.
# The signing key and the RPC URL never reach the process that faces the internet.
PUBLIC_SECRETS = ("audit-hmac-key", "factcheck-api-key")
JOBS_SECRETS = tuple(SECRETS)
# Never in config/prod.env: the secrets, and values the build or the platform provides.
FORBIDDEN = frozenset(SECRETS.values()) | {
    "VITE_FIREBASE_API_KEY",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "SCHEDULER_AUDIENCE",
    "SCHEDULER_SERVICE_ACCOUNT",
    "MODEL_VERSION",
    # C.2: the deployment gives each service its role.
    "SERVICE_ROLE",
}

GOOGLE_CLOUD = (
    "GCP_PROJECT_ID",
    "GCP_PROJECT_NUMBER",
    "GCP_REGION",
    "GCP_WORKLOAD_IDENTITY_PROVIDER",
    "GITHUB_REPOSITORY",
    "MODEL_BUCKET",
)
CLOUD_RUN = (
    "CLOUD_RUN_SERVICE",
    "ARTIFACT_REPOSITORY",
    "CLOUD_RUN_MIN_INSTANCES",
    "CLOUD_RUN_MAX_INSTANCES",
    "CLOUD_RUN_CONCURRENCY",
    "CLOUD_RUN_TIMEOUT",
    "CLOUD_RUN_JOBS_SERVICE",
    "CLOUD_RUN_JOBS_TIMEOUT",
    "CLOUD_RUN_JOBS_MAX_INSTANCES",
    "CLOUD_RUN_JOBS_CONCURRENCY",
)
# The keys that become the revision's environment, read by backend/settings.py.
RUNTIME = (
    "CROWDTRUST_STORE",
    "FIRESTORE_DATABASE",
    "CROWDTRUST_ALLOWED_ORIGINS",
    "CHAIN_ID",
    "CHAIN_CONTRACT_ADDRESS",
    "RECHECK_DAYS",
    "NEW_ACCOUNT_CAP",
    "REPORT_MIN_VOTES",
    "REPORT_NEW_SHARE",
    "REPORT_CONCENTRATION",
    "REPORT_SURGE",
    "REPORT_SAME_EMAIL",
    "CROWD_K",
    "PARAMS_VERSION",
    "STUDY",
    "PRIVACY_NOTICE_VERSION",
    "EXTERNAL_TIMEOUT_S",
    "CHAIN_BATCH_SIZE",
    "CHAIN_CONFIRMATIONS",
    "CHAIN_RECEIPT_WAIT_S",
    "CHAIN_LOW_BALANCE_DAYS",
    "RECHECK_BATCH",
    "RECHECK_MAX_SECONDS",
    "CHECK_LEASE_S",
    "PUBLIC_TIMEOUT_S",
    "STAGE_READING_S",
    "STAGE_CHECKING_CLAIM_S",
    "STAGE_FINDING_FACT_CHECKS_S",
    "CHECKS_PER_MINUTE",
    "CHECKS_PER_DAY",
    "VOTES_PER_MINUTE",
    "VOTES_PER_DAY",
    "REPORTS_PER_MINUTE",
    "REPORTS_PER_DAY",
    "FEEDBACK_PER_MINUTE",
    "MAINTENANCE_MODE",
    "LOG_LEVEL",
)
SCHEDULER = (
    "SCHEDULER_TIME_ZONE",
    "SCHEDULE_RECHECK",
    "SCHEDULE_CHAIN_BATCH",
    "SCHEDULE_CHAIN_DAILY",
)
FRONT_END = (
    "VITE_API_BASE_URL",
    "VITE_WEB_BASE_URL",
    "VITE_FIREBASE_AUTH_DOMAIN",
    "VITE_FIREBASE_PROJECT_ID",
    "VITE_FIREBASE_APP_ID",
    "VITE_GOOGLE_OAUTH_CLIENT_ID",
    "VITE_EXTENSION_PUBLIC_KEY",
    "VITE_EXAMPLE_POST_ID",
    "VITE_AUTH_MODE",
)
# Read by the scheduled checks around the user test (4.3.1, 4.3.5), never by the service, so they
# are not part of a revision's environment. FREEZE is the freeze of 4.1.9, which CI's freeze guard
# (.github/scripts/freeze_guard.py) enforces on pull requests.
CHECKS = ("CHAIN_AUDIT_CONTRACTS", "CHAIN_FIRST_BLOCK", "CHAIN_LOG_SPAN", "FREEZE")
KNOWN = GOOGLE_CLOUD + CLOUD_RUN + RUNTIME + SCHEDULER + FRONT_END + CHECKS

# The once-only identities of 4.1.9, by what they do.
SERVICE_ACCOUNTS = {
    # The public service: Firestore, two secrets, Firebase accounts (DELETE /me).
    "RUN_SERVICE_ACCOUNT": "crowdtrust-api",
    "JOBS_SERVICE_ACCOUNT": "crowdtrust-jobs",  # the internal service: Firestore, the four secrets
    "SCHEDULER_SERVICE_ACCOUNT": "crowdtrust-scheduler",  # Cloud Scheduler's OIDC tokens
    "DEPLOY_SERVICE_ACCOUNT": "crowdtrust-deploy",  # CD, from main only
    "PREVIEW_SERVICE_ACCOUNT": "crowdtrust-preview",  # Hosting preview channels, from pull requests
}


def env_file() -> pathlib.Path:
    """The env file in use: the one CROWDTRUST_ENV_FILE names, or config/prod.env."""
    named = os.environ.get(ENV_FILE_VARIABLE, "")
    return pathlib.Path(named) if named else PROD_ENV


def read(path: pathlib.Path | None = None) -> dict[str, str]:
    """KEY=value lines; blank lines and # comments skipped; a value runs to the end of the line.
    Without a path, the env file in use (env_file())."""
    path = env_file() if path is None else path
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def problems(values: dict[str, str]) -> list[str]:
    found = []
    for key in values:
        if key in FORBIDDEN:
            found.append(f"{key}: a secret, or a value the build sets; never in config/prod.env")
        elif key not in KNOWN:
            found.append(f"{key}: not a setting the deployment knows (infra/config.py)")
    found.extend(f"{key}: missing" for key in KNOWN if key not in values)
    found.extend(audit_contract_problems(values))
    found.extend(audit_read_problems(values))
    if "FREEZE" in values and values["FREEZE"] not in ("true", "false"):
        found.append("FREEZE: true or false, in small letters")
    return found


def audit_contracts(values: dict[str, str]) -> list[str]:
    """The --contract values of the nightly audit check (tools/verify_audit.py), in order. While
    CHAIN_AUDIT_CONTRACTS is empty, the one contract in use; once the service has moved to a new
    contract (a database restore, a new signing key), every contract of the record, oldest first,
    each later one as ADDRESS@FIRST-DAY, separated by spaces (docs/chain/README.md)."""
    listed = values.get("CHAIN_AUDIT_CONTRACTS", "").split()
    if listed:
        return listed
    in_use = values.get("CHAIN_CONTRACT_ADDRESS", "")
    return [in_use] if in_use else []


def audit_contract_problems(values: dict[str, str]) -> list[str]:
    """A list of contracts must end with the contract in use: the check reads yesterday's root
    from the last one, and the service records on CHAIN_CONTRACT_ADDRESS."""
    listed = values.get("CHAIN_AUDIT_CONTRACTS", "").split()
    if not listed:
        return []
    last_address = listed[-1].partition("@")[0]
    if last_address.lower() != values.get("CHAIN_CONTRACT_ADDRESS", "").lower():
        return [
            "CHAIN_AUDIT_CONTRACTS: its last contract must be CHAIN_CONTRACT_ADDRESS, "
            "the contract in use"
        ]
    return []


def audit_read_problems(values: dict[str, str]) -> list[str]:
    """The nightly audit check hands CHAIN_FIRST_BLOCK and CHAIN_LOG_SPAN to
    tools/verify_audit.py as --from-block and --span: each is empty, or a whole number, the
    block 0 or more and the span 1 or more."""
    found = []
    for key, least in (("CHAIN_FIRST_BLOCK", 0), ("CHAIN_LOG_SPAN", 1)):
        value = values.get(key, "")
        if value and not (value.isascii() and value.isdigit() and int(value) >= least):
            found.append(f"{key}: empty, or a whole number of at least {least}")
    return found


def bindings(secrets: tuple[str, ...]) -> str:
    """--set-secrets' value: VARIABLE=secret:latest, comma-separated."""
    return ",".join(f"{SECRETS[name]}={name}:latest" for name in secrets)


def names(values: dict[str, str]) -> dict[str, str]:
    """The derived names. A service's URL is Cloud Run's deterministic one,
    https://SERVICE-PROJECT_NUMBER.REGION.run.app; the internal service's is the audience of the
    scheduler's tokens and the target of its jobs."""
    project = values.get("GCP_PROJECT_ID", "")
    number = values.get("GCP_PROJECT_NUMBER", "")
    region = values.get("GCP_REGION", "asia-southeast1")
    service = values.get("CLOUD_RUN_SERVICE", "crowdtrust-api")
    jobs_service = values.get("CLOUD_RUN_JOBS_SERVICE", "crowdtrust-jobs")
    repository = values.get("ARTIFACT_REPOSITORY", "crowdtrust")
    derived = {
        key: f"{account}@{project}.iam.gserviceaccount.com"
        for key, account in SERVICE_ACCOUNTS.items()
    }
    derived.update(
        {
            "IMAGE": f"{region}-docker.pkg.dev/{project}/{repository}/api",
            "SERVICE_URL": f"https://{service}-{number}.{region}.run.app",
            "JOBS_SERVICE_URL": f"https://{jobs_service}-{number}.{region}.run.app",
            "SMOKE_TAG": "smoke",
            "SECRET_BINDINGS": bindings(PUBLIC_SECRETS),
            "JOBS_SECRET_BINDINGS": bindings(JOBS_SECRETS),
            "WIF_POOL": "github",
            "WIF_PROVIDER": "crowdtrust",
            # 4.1.7, C.2: the request logs, which hold client addresses, are kept in a bucket of
            # the project's region for 30 days; the _Default sink writes to it.
            "LOG_BUCKET": "crowdtrust-logs",
        }
    )
    return derived


DEFAULT_DATABASE = "(default)"


def database_id(values: dict[str, str]) -> str:
    """The Firestore database in use (C.4): FIRESTORE_DATABASE, or (default) when it is empty, as
    the service reads it (backend/settings.py)."""
    return values.get("FIRESTORE_DATABASE") or DEFAULT_DATABASE


def name_the_database(values: dict[str, str], path: pathlib.Path) -> bool:
    """Writes the database in use into the `firestore` section of firebase.json, so that CD's
    step 4 deploys the rules and the indexes to it (4.2.5, C.8: after a restore the service uses
    a new database). firebase.json cannot read a setting itself. With (default) the file is left
    as it is, since a section without `database` already means (default). Returns whether the
    file was changed.

    The `database` key of the single-object form is taken from firebase-tools' schema of
    firebase.json; no Firebase product page shows it."""
    database = database_id(values)
    if database == DEFAULT_DATABASE:
        return False
    firebase = json.loads(path.read_text(encoding="utf-8"))
    firebase["firestore"]["database"] = database
    path.write_text(json.dumps(firebase, indent=2) + "\n", encoding="utf-8", newline="\n")
    return True


ROLES = ("public", "internal")


def runtime_env(values: dict[str, str], role: str) -> dict[str, str]:
    """A revision's environment: the service's section, the project for Firestore and Firebase, and
    the service's SERVICE_ROLE; only the internal service gets the scheduler's audience (its own
    URL) and account, which only its routes check. The secrets are mounted separately
    (SECRET_BINDINGS, JOBS_SECRET_BINDINGS) and MODEL_VERSION is baked into the image."""
    if role not in ROLES:
        raise ValueError(f"role {role!r}: public or internal")
    derived = names(values)
    env = {key: values.get(key, "") for key in RUNTIME}
    env.update(
        {
            "GOOGLE_CLOUD_PROJECT": values.get("GCP_PROJECT_ID", ""),
            "FIREBASE_PROJECT_ID": values.get("GCP_PROJECT_ID", ""),
            "SERVICE_ROLE": role,
        }
    )
    if role == "internal":
        env["SCHEDULER_AUDIENCE"] = derived["JOBS_SERVICE_URL"]
        env["SCHEDULER_SERVICE_ACCOUNT"] = derived["SCHEDULER_SERVICE_ACCOUNT"]
    return env


# 4.1.7, table 4.6: the website's content security policy in firebase.json names two addresses of
# the deployment. Hosting substitutes nothing, so the file holds these tokens until CD fills them.
API_ORIGIN_TOKEN = "__API_ORIGIN__"  # in connect-src: the API's origin
AUTH_DOMAIN_TOKEN = "__AUTH_DOMAIN__"  # in frame-src: the sign-in domain (C.2)
# A host name, with a port for the API's; nothing that could end a directive or add a source.
HOST = re.compile(r"[A-Za-z0-9.-]+")
HOST_AND_PORT = re.compile(r"[A-Za-z0-9.-]+(:[0-9]+)?")


def hosting_addresses(values: dict[str, str]) -> dict[str, str]:
    """Each token of firebase.json -> its value: the origin of VITE_API_BASE_URL (scheme and host,
    no path) and VITE_FIREBASE_AUTH_DOMAIN. ValueError when either is empty or not as expected."""
    api = values.get("VITE_API_BASE_URL", "")
    domain = values.get("VITE_FIREBASE_AUTH_DOMAIN", "")
    if not api:
        raise ValueError("VITE_API_BASE_URL is empty")
    parts = urllib.parse.urlsplit(api)
    # NFR-SC-4: the API is reached over https only.
    if parts.scheme != "https" or not HOST_AND_PORT.fullmatch(parts.netloc):
        raise ValueError(f"VITE_API_BASE_URL must be an https:// address, not {api!r}")
    if not domain:
        raise ValueError("VITE_FIREBASE_AUTH_DOMAIN is empty")
    if not HOST.fullmatch(domain):
        raise ValueError(f"VITE_FIREBASE_AUTH_DOMAIN must be a host name alone, not {domain!r}")
    return {API_ORIGIN_TOKEN: f"https://{parts.netloc}", AUTH_DOMAIN_TOKEN: domain}


def fill_hosting_headers(text: str, addresses: dict[str, str]) -> str:
    """firebase.json's text with every token replaced; nothing else changes. ValueError when a
    token is missing, as it is in a file that was filled already."""
    for token, value in addresses.items():
        if token not in text:
            raise ValueError(f"{token} is not in firebase.json (filled already?)")
        text = text.replace(token, value)
    return text


def write_hosting_headers(values: dict[str, str], hosting: pathlib.Path) -> int:
    """Fills the file in place, or writes nothing and says why."""
    try:
        # Bytes in and out, so the file keeps its line endings.
        text = fill_hosting_headers(hosting.read_bytes().decode("utf-8"), hosting_addresses(values))
    except ValueError as problem:
        sys.stderr.write(f"{hosting.name}: {problem}; nothing written\n")
        return 1
    hosting.write_bytes(text.encode("utf-8"))
    sys.stdout.write(f"{hosting.name}: the content security policy names the API and sign-in\n")
    return 0


def main(
    argv: list[str] | None = None,
    path: pathlib.Path | None = None,
    hosting: pathlib.Path = FIREBASE_JSON,
) -> int:
    args = sys.argv[1:] if argv is None else argv
    path = env_file() if path is None else path
    command = args[0] if args else "check"
    values = read(path)
    # infra/lib.sh looks the number up when the file does not have it yet.
    values["GCP_PROJECT_NUMBER"] = values.get("GCP_PROJECT_NUMBER") or os.environ.get(
        "GCP_PROJECT_NUMBER", ""
    )
    found = problems(values)
    if found:
        sys.stderr.write(f"{path.name}:\n  " + "\n  ".join(found) + "\n")
        return 1
    if command == "check":
        sys.stdout.write(f"{path.name}: every key known, no secret\n")
    elif command == "env":
        sys.stdout.write("".join(f"{key}={value}\n" for key, value in names(values).items()))
    elif command == "audit-contracts":
        sys.stdout.write("".join(f"{contract}\n" for contract in audit_contracts(values)))
    elif command == "runtime-yaml" and len(args) == 2 and args[1] in ROLES:
        env = runtime_env(values, args[1])
        sys.stdout.write("".join(f"{key}: {json.dumps(value)}\n" for key, value in env.items()))
    elif command == "firestore-database" and len(args) <= 2:
        firebase = pathlib.Path(args[1]) if len(args) == 2 else FIREBASE_JSON
        if name_the_database(values, firebase):
            sys.stdout.write(f"{firebase.name}: the database {database_id(values)}\n")
        else:
            sys.stdout.write(f"{firebase.name}: the database (default), unchanged\n")
    elif command == "hosting-headers":
        return write_hosting_headers(values, hosting)
    else:
        sys.stderr.write(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
