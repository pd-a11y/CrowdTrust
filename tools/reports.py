"""The reports of a problem, for the person on call (system design 4.1.6, 4.2.5, UC-14): "Report a
problem" is the operations channel for fact-checks matched to the wrong post, broken links and an
author's request to remove their record, and this script is how the team reads it.

    python tools/reports.py --env config/prod.env
    python tools/reports.py --env config/prod.env --option different_claim --since 2026-10-12

It lists the stored reports, newest first, one line each: the Malaysian day the report was first
sent, the post, the option, how many times the same report was sent, and the reader's note. It
prints the report's own fields and nothing else (a report holds no account and no IP, table 4.3),
and it writes nothing. `--option` keeps one option; `--since <day>` keeps the reports first sent
on that day or later. A report is kept 30 days (table 4.4).

It runs on production's settings and the administrator's own credentials (tools/admin.py). The
exit status is 0, and 2 when the environment is not production's.
"""

import argparse
import pathlib
import sys
from datetime import date

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from tools import admin  # noqa: E402

# The contract's options of "Report a problem" (docs/api/openapi.yaml, ReportRequest).
OPTIONS = ("different_claim", "broken_link", "other")


def a_day(text: str) -> str:
    return date.fromisoformat(text).isoformat()


def line(report: dict) -> str:
    """One report: the day, the post, the option, the count, then the note as the reader wrote it,
    on one line."""
    note = " ".join(report["note"].split())
    return (
        f"{report['day']}  {report['post_id']}  {report['option']}  "
        f"x{report['count']}  {note or '(no note)'}"
    )


def main(argv=None, service=None) -> int:
    """`service` is for the tests, which run the script on the memory store; the administrator
    leaves it out and the env file decides."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--env", required=service is None, type=pathlib.Path, help="production's config/prod.env"
    )
    parser.add_argument("--option", choices=OPTIONS, help="only the reports with this option")
    parser.add_argument("--since", type=a_day, help="only reports first sent on this day or later")
    args = parser.parse_args(argv)
    if service is None:
        service = admin.production_service(args.env)
    reports = service.problem_reports(args.option, args.since)
    for report in reports:
        print(line(report))
    print(f"{len(reports)} reports (nothing written).")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# $env:GOOGLE_CLOUD_PROJECT='crowdtrust-1226'; python tools\reports.py --env config\prod.env
# python tools\reports.py --env config\prod.env --since 2026-12-02
# python tools\reports.py --env config\prod.env --option broken_link
# three options different_claim; broken_link; other
# python tools\reports.py --env config\prod.env --option other --since 2026-12-01
