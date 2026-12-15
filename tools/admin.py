"""What the administrator's scripts share (system design C.2: administrative operations are run
with a personal account): production's settings, read from an env file, and the service the
scripts run on.

`production_service(env_file)` reads the KEY=VALUE lines of the env file (config/prod.env) into
the environment, so the settings are the deployment's; refuses unless they name the hosted store
(CROWDTRUST_STORE=firestore) and GOOGLE_CLOUD_PROJECT is set; and returns
`backend.main.admin_service` on those settings: Firestore under the administrator's own
Application Default Credentials (`gcloud auth application-default login`), so the Data Access
audit logs record the writes under that account, with no chain and no key.

The scripts write through the store, not through the API: maintenance mode, which holds the
routes, does not hold them.
"""

import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

# The exit status of a script whose environment is not production's.
NOT_PRODUCTION = 2


def env_lines(path) -> dict[str, str]:
    """The KEY=VALUE lines of an env file; comments and blank lines are skipped, and a value runs
    to the end of its line (config/prod.env's own rule)."""
    found = {}
    for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        found[key.strip()] = value.strip()
    return found


def refusal() -> str | None:
    """Why a script will not run in this environment, or None: it runs only against the hosted
    store, in a named project."""
    if os.environ.get("CROWDTRUST_STORE") != "firestore":
        return "the env file does not set CROWDTRUST_STORE=firestore"
    if not os.environ.get("GOOGLE_CLOUD_PROJECT"):
        return "set GOOGLE_CLOUD_PROJECT to production's project"
    return None


def production_service(env_file):
    """The administrator's service on production's settings, or SystemExit(NOT_PRODUCTION) when
    the environment does not name production's Firestore.

    backend.main builds the API app when it is imported, from the environment as it is then. It
    is imported before production's values are loaded, so what it builds at import is the
    laptop's app, never production's: the scripts use only the service built here, and an app on
    production's settings would open a second client to production's Firestore for nothing."""
    from backend import main as composition

    os.environ.update(env_lines(env_file))
    refused = refusal()
    if refused:
        print(f"refused: {refused}", file=sys.stderr)
        raise SystemExit(NOT_PRODUCTION)
    from backend.settings import Settings

    return composition.admin_service(Settings())
