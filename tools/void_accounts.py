"""The runbook's item on voiding a group of suspicious accounts (system design 4.1.7, 4.2.5, C.2):
the person on call reads a day's report of suspicious votes, checks it, and voids a group of
accounts.

    python tools/void_accounts.py report 2026-10-12 --env config/prod.env
    python tools/void_accounts.py void <uid> [<uid> ...] --env config/prod.env [--yes]

`report <day>` computes that day's report again from the store, as the daily job did, and prints
each listed post with its four quantities and its account groups: the new accounts on the side
most votes took, and the accounts that share a normalised email with another voter of the day.
It prints account ids, never an email, and writes nothing.

`void <uid> ...` without --yes prints what voiding the accounts would do and writes nothing. With
--yes each account is disabled, then its votes on open posts are released, one transaction each,
and the script prints what it did: per account and in total, the votes released, the votes left
on posts whose verdict is published (their score is the fact-check's) and the votes left on
posts a correction pauses for the day, which running the same command the next day releases.

It runs on production's settings and the administrator's own credentials (tools/admin.py), so
the Data Access audit logs record the writes under that account (C.2). The exit status is 0 on
success, 1 when the service refuses (an account with no record, which stops the whole call
before any write), and 2 when the environment is not production's.
"""

import argparse
import json
import pathlib
import sys
from datetime import date

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from tools import admin  # noqa: E402


def show(title: str, value) -> None:
    print(title)
    print(json.dumps(value, indent=2, ensure_ascii=False))


def a_day(text: str) -> str:
    """A day as YYYY-MM-DD, the Malaysian day the report is for."""
    return date.fromisoformat(text).isoformat()


def report(service, day: str) -> int:
    """The listed posts of `day` with their account groups; nothing is written."""
    listed = [
        {
            **post.event_fields(),
            "new_on_majority": list(post.new_on_majority),
            "same_email": list(post.same_email),
        }
        for post in service.suspicious_votes(day)
    ]
    if not listed:
        print(f"No post is listed for {day} (nothing written).")
        return 0
    show(f"Listed for {day} (nothing written):", listed)
    return 0


def void(service, uids: list[str], yes: bool) -> int:
    """The preview without --yes, the voiding with it. A refusal of the service (its errors carry
    a `code`) prints the reason and exits 1, having written nothing."""
    try:
        if yes:
            summary = service.void_accounts(uids)
            title = "Voided:"
        else:
            summary = service.preview_void(uids)
            title = "Would void (nothing written; run again with --yes):"
    except Exception as error:
        # tools/ imports only backend.main and the settings, so the service's error is known
        # by its `code`; anything else is a fault, raised as it is.
        code = getattr(error, "code", None)
        if code is None:
            raise
        print(f"refused ({code}): {error}")
        return 1
    show(title, summary)
    if summary["votes_left_paused"]:
        print("Some votes are on posts paused today: run the same command again tomorrow.")
    return 0


def main(argv=None, service=None) -> int:
    """`service` is for the tests, which run the script on the memory store; the administrator
    leaves it out and the env file decides."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    shown = commands.add_parser("report", help="print a day's listed posts and account groups")
    shown.add_argument("day", type=a_day, help="the Malaysian day, YYYY-MM-DD")
    voided = commands.add_parser("void", help="void accounts; without --yes, only show it")
    voided.add_argument("uids", nargs="+", help="the accounts' ids")
    voided.add_argument("--yes", action="store_true", help="void them; without --yes, only show")
    for command in (shown, voided):
        command.add_argument(
            "--env",
            required=service is None,
            type=pathlib.Path,
            help="production's config/prod.env",
        )
    args = parser.parse_args(argv)
    if service is None:
        service = admin.production_service(args.env)
    if args.command == "report":
        return report(service, args.day)
    return void(service, args.uids, args.yes)


if __name__ == "__main__":
    sys.exit(main())
