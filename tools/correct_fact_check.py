"""docs/runbook.md, section 6 (system design 4.2.5): an administrator, after checking a report,
undoes a fact-check that was matched to the wrong post.

    python tools/correct_fact_check.py x:1845000000000000000 --env config/prod.env [--yes]

The script runs on production's settings and the administrator's own credentials
(tools/admin.py): the env file's values, so the blend uses production's CROWD_K and
PARAMS_VERSION, and Firestore under Application Default Credentials, so the Data Access audit logs
record the writes under that account (C.2). The correction's entry takes the post's pseudonym
from the post document (C.8) and keeps the PARAMS_VERSION its blend used (4.1.4.7).

Without --yes it reads the post and prints what the correction would do, writing nothing. With
--yes it runs the correction, one transaction, and prints what it did: a history entry of cause
correction, the score back to the blended index, the settled reputations taken back, the
fact-check excluded from the post, and voting closed until the next Malaysian day. The exit status
is 0 on success, 1 when the post is refused (no such post, or no verdict this service settled), and
2 when the environment is not production's.
"""

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from tools import admin  # noqa: E402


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
        service = admin.production_service(args.env)
    return run(args, service)


if __name__ == "__main__":
    sys.exit(main())
