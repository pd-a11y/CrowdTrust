"""Item six of the runbook (system design 4.2.5): an administrator, after checking a report,
undoes a fact-check that was matched to the wrong post.

    python tools/correct_fact_check.py x:1845000000000000000 --env config/prod.env [--yes]

The script reads the KEY=VALUE lines of the env file (production's settings, so the blend uses
production's CROWD_K and PARAMS_VERSION) and refuses to run unless CROWDTRUST_STORE=firestore and
GOOGLE_CLOUD_PROJECT are set. It writes to Firestore with the administrator's own Application
Default Credentials (`gcloud auth application-default login`), so the Data Access audit logs
record the writes under that account (C.2). It needs no key: the pseudonym comes from the post's
tail entry.

Without --yes it reads the post and prints what the correction would do, writing nothing. With
--yes it runs the correction, one transaction, and prints what it did: a history entry of cause
correction, the score back to the blended index, the settled reputations taken back, the
fact-check excluded from the post, and voting closed until the next Malaysian day. The exit status
is 0 on success, 1 when the post is refused (no such post, or no verdict this service settled), and
2 when the environment is not production's.
"""

import argparse
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


def env_lines(path: pathlib.Path) -> dict[str, str]:
    """The KEY=VALUE lines of an env file; comments and blank lines are skipped, and a value runs
    to the end of its line (config/prod.env's own rule)."""
    found = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        found[key.strip()] = value.strip()
    return found


def production_service(env_file: pathlib.Path):
    """The administrator's service (backend.main.admin_service) on production's settings, or
    SystemExit(2) when the environment does not name production's Firestore.

    backend.main builds the API app when it is imported, from the environment as it is then; it
    is imported before production's values are loaded, so that what it builds at import is the
    laptop's app, never production's (which refuses to start without the HMAC key)."""
    from backend import main as composition

    os.environ.update(env_lines(env_file))
    if os.environ.get("CROWDTRUST_STORE") != "firestore":
        print("refused: the env file does not set CROWDTRUST_STORE=firestore", file=sys.stderr)
        raise SystemExit(2)
    if not os.environ.get("GOOGLE_CLOUD_PROJECT"):
        print("refused: set GOOGLE_CLOUD_PROJECT to production's project", file=sys.stderr)
        raise SystemExit(2)
    from backend.settings import Settings

    return composition.admin_service(Settings())


def show(title: str, summary: dict) -> None:
    print(title)
    print(json.dumps(summary, indent=2, ensure_ascii=False))


def run(args: argparse.Namespace, service) -> int:
    """The preview without --yes, the correction with it. A refusal of the service (its errors
    carry a `code`) prints the reason and exits 1, having written nothing."""
    try:
        if args.yes:
            summary = service.correct_fact_check(args.post_id)
            title = "Corrected:"
        else:
            summary = service.preview_correction(args.post_id)
            title = "Would correct (nothing written; run again with --yes):"
    except Exception as error:
        # tools/ imports only backend.main and the settings, so the service's error is known
        # by its `code`; anything else is a fault, raised as it is.
        code = getattr(error, "code", None)
        if code is None:
            raise
        print(f"refused ({code}): {error}")
        return 1
    show(title, summary)
    return 0


def main(argv=None, service=None) -> int:
    """`service` is for the tests, which run the script on the memory store; the administrator
    leaves it out and the env file decides."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("post_id", help="the post's id, such as x:1845000000000000000")
    parser.add_argument(
        "--env", required=service is None, type=pathlib.Path, help="production's config/prod.env"
    )
    parser.add_argument("--yes", action="store_true", help="run it; without --yes, only show it")
    args = parser.parse_args(argv)
    if service is None:
        service = production_service(args.env)
    return run(args, service)


if __name__ == "__main__":
    sys.exit(main())
