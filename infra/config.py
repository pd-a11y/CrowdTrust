"""The production environment's names, derived from config/prod.env in one place (system design
4.1.9), so the CD workflow and the infra/ scripts agree on them.

    python infra/config.py check                  # only known keys and no secret
    python infra/config.py env                    # KEY=value lines of the derived names
    python infra/config.py runtime-yaml public    # a revision's environment, for --env-vars-file:
    python infra/config.py runtime-yaml internal  #   the public service's, or the internal one's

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
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROD_ENV = ROOT / "config" / "prod.env"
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
KNOWN = GOOGLE_CLOUD + CLOUD_RUN + RUNTIME + SCHEDULER + FRONT_END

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


def main(argv: list[str] | None = None, path: pathlib.Path | None = None) -> int:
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
    elif command == "runtime-yaml" and len(args) == 2 and args[1] in ROLES:
        env = runtime_env(values, args[1])
        sys.stdout.write("".join(f"{key}: {json.dumps(value)}\n" for key, value in env.items()))
    else:
        sys.stderr.write(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
