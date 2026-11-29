"""The production environment's names, derived from config/prod.env in one place (system design
4.1.9), so the CD workflow and the infra/ scripts agree on them.

    python infra/config.py check         # the file holds only known keys and no secret
    python infra/config.py env           # KEY=value lines of the derived names (GITHUB_ENV, eval)
    python infra/config.py runtime-yaml  # the Cloud Run revision's environment, for --env-vars-file

The service accounts, the image, the service's URL and the secrets' names follow from the project
and the region; nothing here is a secret.
"""

import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROD_ENV = ROOT / "config" / "prod.env"

# The four secrets of 4.1.7: the name in Secret Manager -> the variable the service reads.
SECRETS = {
    "audit-hmac-key": "AUDIT_HMAC_KEY",
    "chain-private-key": "CHAIN_PRIVATE_KEY",
    "chain-rpc-url": "CHAIN_RPC_URL",
    "factcheck-api-key": "FACTCHECK_API_KEY",
}
# Never in config/prod.env: the secrets, and values the build or the platform provides.
FORBIDDEN = frozenset(SECRETS.values()) | {
    "VITE_FIREBASE_API_KEY",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "SCHEDULER_AUDIENCE",
    "SCHEDULER_SERVICE_ACCOUNT",
    "MODEL_VERSION",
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
)
# The keys that become the revision's environment, read by backend/settings.py.
RUNTIME = (
    "CROWDTRUST_STORE",
    "CROWDTRUST_ALLOWED_ORIGINS",
    "CHAIN_ID",
    "CHAIN_CONTRACT_ADDRESS",
    "RECHECK_DAYS",
    "NEW_ACCOUNT_CAP",
    "NEW_ACCOUNT_DAYS",
    "CROWD_K",
    "PARAMS_VERSION",
    "STUDY",
    "PRIVACY_NOTICE_VERSION",
    "EXTERNAL_TIMEOUT_S",
    "CHAIN_BATCH_SIZE",
    "RECHECK_BATCH",
    "CHECK_LEASE_S",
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
    "RUN_SERVICE_ACCOUNT": "crowdtrust-api",  # the service: Firestore, the four secrets, accounts
    "SCHEDULER_SERVICE_ACCOUNT": "crowdtrust-scheduler",  # Cloud Scheduler's OIDC tokens
    "DEPLOY_SERVICE_ACCOUNT": "crowdtrust-deploy",  # CD, from main only
    "PREVIEW_SERVICE_ACCOUNT": "crowdtrust-preview",  # Hosting preview channels, from pull requests
}


def read(path: pathlib.Path = PROD_ENV) -> dict[str, str]:
    """KEY=value lines; blank lines and # comments skipped; a value runs to the end of the line."""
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


def names(values: dict[str, str]) -> dict[str, str]:
    """The derived names. The service's URL is Cloud Run's deterministic one,
    https://SERVICE-PROJECT_NUMBER.REGION.run.app, which the scheduler's tokens name as audience."""
    project = values.get("GCP_PROJECT_ID", "")
    number = values.get("GCP_PROJECT_NUMBER", "")
    region = values.get("GCP_REGION", "asia-southeast1")
    service = values.get("CLOUD_RUN_SERVICE", "crowdtrust-api")
    repository = values.get("ARTIFACT_REPOSITORY", "crowdtrust")
    derived = {
        key: f"{account}@{project}.iam.gserviceaccount.com"
        for key, account in SERVICE_ACCOUNTS.items()
    }
    derived.update(
        {
            "IMAGE": f"{region}-docker.pkg.dev/{project}/{repository}/api",
            "SERVICE_URL": f"https://{service}-{number}.{region}.run.app",
            "SMOKE_TAG": "smoke",
            "SECRET_BINDINGS": ",".join(f"{env}={name}:latest" for name, env in SECRETS.items()),
            "WIF_POOL": "github",
            "WIF_PROVIDER": "crowdtrust",
        }
    )
    return derived


def runtime_env(values: dict[str, str]) -> dict[str, str]:
    """The revision's environment: the service's section, the project for Firestore and Firebase,
    and the scheduler's audience and account. The secrets are mounted separately (SECRET_BINDINGS)
    and MODEL_VERSION is baked into the image."""
    derived = names(values)
    env = {key: values.get(key, "") for key in RUNTIME}
    env.update(
        {
            "GOOGLE_CLOUD_PROJECT": values.get("GCP_PROJECT_ID", ""),
            "FIREBASE_PROJECT_ID": values.get("GCP_PROJECT_ID", ""),
            "SCHEDULER_AUDIENCE": derived["SERVICE_URL"],
            "SCHEDULER_SERVICE_ACCOUNT": derived["SCHEDULER_SERVICE_ACCOUNT"],
        }
    )
    return env


def main(argv: list[str] | None = None, path: pathlib.Path = PROD_ENV) -> int:
    args = sys.argv[1:] if argv is None else argv
    command = args[0] if args else "check"
    values = read(path)
    # infra/lib.sh looks the number up when the file does not have it yet.
    values["GCP_PROJECT_NUMBER"] = values.get("GCP_PROJECT_NUMBER") or os.environ.get(
        "GCP_PROJECT_NUMBER", ""
    )
    found = problems(values)
    if found:
        sys.stderr.write("config/prod.env:\n  " + "\n  ".join(found) + "\n")
        return 1
    if command == "check":
        sys.stdout.write("config/prod.env: every key known, no secret\n")
    elif command == "env":
        sys.stdout.write("".join(f"{key}={value}\n" for key, value in names(values).items()))
    elif command == "runtime-yaml":
        sys.stdout.write(
            "".join(f"{key}: {json.dumps(value)}\n" for key, value in runtime_env(values).items())
        )
    else:
        sys.stderr.write(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
