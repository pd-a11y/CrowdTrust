#!/usr/bin/env python3
"""CD, between the push of the image and the first revision (system design 4.3, appendix D): the
image's vulnerability scan by Artifact Analysis, which stops the deployment on a HIGH or CRITICAL
finding, so such an image never runs, unless the list of accepted findings lets the finding through.

    python .github/scripts/image_scan.py --project <project id> \\
        --image <region>-docker.pkg.dev/<project>/<repository>/api@sha256:<digest> [--wait 900] \\
        [--accepted .github/image-scan-accepted.toml]

The access token is read from the environment variable ACCESS_TOKEN (gcloud auth
print-access-token). The scan starts by itself when the image is pushed and runs on its own time,
so the script first waits, at most --wait seconds, until the image's DISCOVERY occurrence says the
analysis finished (FINISHED_SUCCESS or COMPLETE); a failed or unsupported scan, or no result in
time, stops the deployment too. Then it reads the image's VULNERABILITY occurrences and counts
them by severity: the distribution's own (effectiveSeverity) where there is one, the
vulnerability's (severity) otherwise.

The list of accepted findings (4.3.3, appendix D.3) is for the base image's findings that its
distribution has not fixed yet; without --accepted nothing is accepted. A HIGH or CRITICAL finding
is let through only when, for every package it affects, the package is one of the operating system,
the scan says that there is no fix yet, and an entry that has not expired names the finding and the
package. What the scan does not say counts against the finding. Each finding let through is a
warning in every run and a row of the run's summary; an entry that matches nothing is a warning. A
list with a mistake in it stops the deployment (exit status 2) before the scan is waited for.

Both reads are the Container Analysis API's occurrences list, filtered by kind and by the image's
resource URL (https:// and the image by its digest).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import tomllib
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import NamedTuple, TextIO

API = "https://containeranalysis.googleapis.com/v1"
FINISHED = {"FINISHED_SUCCESS", "COMPLETE"}
FAILED = {"FINISHED_FAILED", "FINISHED_UNSUPPORTED"}
BLOCKING = ("CRITICAL", "HIGH")
# The response of one GET: a URL in, the decoded JSON out.
Fetch = Callable[[str], dict]


class Accepted(NamedTuple):
    """One entry of the list: one finding in one package."""

    id: str
    package: str
    expires: date  # the last day it counts, UTC
    reason: str


# The list, by the finding's id and the package's name.
AcceptedList = dict[tuple[str, str], Accepted]


class BrokenList(Exception):
    """The list of accepted findings has a mistake in it."""


def load_accepted(path: str) -> AcceptedList:
    """The list in the file, each entry checked; BrokenList on the first mistake."""
    try:
        with open(path, "rb") as file:
            content = tomllib.load(file)
    except (OSError, ValueError) as error:
        raise BrokenList(f"cannot be read: {error}") from error
    entries = content.pop("accepted", [])
    if content:
        raise BrokenList(f"unknown key: {', '.join(sorted(content))}")
    if not isinstance(entries, list):
        raise BrokenList("accepted is not a list of [[accepted]] tables")
    accepted: AcceptedList = {}
    for number, entry in enumerate(entries, 1):
        where = f"entry {number}"
        if not isinstance(entry, dict):
            raise BrokenList(f"{where} is not a table")
        for key in Accepted._fields:
            if key not in entry:
                raise BrokenList(f"{where} has no {key}")
        unknown = entry.keys() - set(Accepted._fields)
        if unknown:
            raise BrokenList(f"{where} has an unknown key: {', '.join(sorted(unknown))}")
        for key in ("id", "package", "reason"):
            if not isinstance(entry[key], str) or not entry[key].strip():
                raise BrokenList(f"{where}: {key} is not a text, or an empty one")
        # A date-time is a date to isinstance, and cannot be compared with one.
        if type(entry["expires"]) is not date:
            raise BrokenList(f"{where}: expires is not a date (2027-01-15, without quotes)")
        key = (entry["id"], entry["package"])
        if key in accepted:
            raise BrokenList(f"{where} repeats {key[0]} in {key[1]}")
        accepted[key] = Accepted(**entry)
    return accepted


def fetch_with(token: str) -> Fetch:
    """A GET with the deployer's access token."""

    def fetch(url: str) -> dict:
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    return fetch


def occurrences(fetch: Fetch, project: str, kind: str, resource: str) -> list[dict]:
    """Every occurrence of one kind for the image, page by page."""
    query = {"filter": f'(kind="{kind}" AND resourceUrl="{resource}")', "pageSize": "1000"}
    found: list[dict] = []
    while True:
        page = fetch(f"{API}/projects/{project}/occurrences?{urllib.parse.urlencode(query)}")
        found.extend(page.get("occurrences", []))
        token = page.get("nextPageToken")
        if not token:
            return found
        query["pageToken"] = token


def analysis_status(fetch: Fetch, project: str, resource: str) -> str | None:
    """The scan's state from the image's DISCOVERY occurrence; None while there is none yet."""
    for occurrence in occurrences(fetch, project, "DISCOVERY", resource):
        status = occurrence.get("discovery", {}).get("analysisStatus")
        if status:
            return status
    return None


def wait_for_scan(
    fetch: Fetch,
    project: str,
    resource: str,
    wait: float,
    interval: float,
    sleep=time.sleep,
    clock=time.monotonic,
) -> str:
    """Polls until the scan finished, failed or the time ran out; returns the last state seen."""
    deadline = clock() + wait
    while True:
        status = analysis_status(fetch, project, resource)
        if status in FINISHED or status in FAILED or clock() >= deadline:
            return status or "NO_RESULT"
        sleep(interval)


def severity(occurrence: dict) -> str:
    vulnerability = occurrence.get("vulnerability", {})
    return vulnerability.get("effectiveSeverity") or vulnerability.get("severity") or "UNKNOWN"


def blocking(found: list[dict]) -> list[dict]:
    """The findings that stop the deployment, unless the list lets them through."""
    return [occurrence for occurrence in found if severity(occurrence) in BLOCKING]


def note_id(occurrence: dict) -> str:
    """The end of the note's name, projects/<provider>/notes/<id>: a CVE's number, for one."""
    return occurrence.get("noteName", "").rpartition("/notes/")[2]


def packages(occurrence: dict) -> list[dict]:
    """The finding's affected packages."""
    return occurrence.get("vulnerability", {}).get("packageIssue", [])


def entry_for(occurrence: dict, issue: dict, accepted: AcceptedList) -> Accepted | None:
    return accepted.get((note_id(occurrence), issue.get("affectedPackage", "")))


def unacceptable(occurrence: dict, issue: dict) -> str:
    """Why no entry can accept the finding in this package; empty when one can. The API leaves out
    a fixAvailable that is false, so the fixed version must say itself that there is none: its
    kind is then MAXIMUM."""
    if not issue.get("affectedPackage"):
        return "the scan does not name the package"
    if issue.get("packageType") != "OS":
        kind = issue.get("packageType") or "unknown"
        return f"a package of type {kind}, not of the operating system"
    fixed = issue.get("fixedVersion", {}).get("kind")
    says_fixed = [part.get("fixAvailable", False) for part in (occurrence["vulnerability"], issue)]
    if says_fixed != [False, False] or fixed == "NORMAL":
        return "a fix is available"
    if fixed != "MAXIMUM":
        return "the scan does not say that there is no fix"
    return ""


def refusals(occurrence: dict, accepted: AcceptedList, today: date) -> list[str]:
    """Why the finding stops the deployment, package by package; empty when it is let through."""
    if not packages(occurrence):
        return ["the scan names no package"]
    refused = []
    for issue in packages(occurrence):
        entry = entry_for(occurrence, issue, accepted)
        why = unacceptable(occurrence, issue)
        reasons = [why] if why else []
        if entry is None:
            if not why:
                reasons.append("no fix yet, and no entry accepts it")
        elif entry.expires < today:
            reasons.append(f"its entry expired, the last day was {entry.expires}")
        elif why:
            reasons.append(f"its entry, until {entry.expires}, does not count")
        if reasons:
            version = issue.get("affectedVersion", {}).get("fullName", "")
            name = f"{issue.get('affectedPackage', '')} {version}".strip() or "a package"
            refused.append(f"{name}: {'; '.join(reasons)}")
    return refused


def one_line(text: str) -> str:
    """The text as one line: a second one would be a line, or a command, of the log's own."""
    return " ".join(text.split())


def report(passed: list[dict], accepted: AcceptedList, out: TextIO, summary: str | None) -> None:
    """A warning for each package of each finding let through, and their rows in the summary."""
    rows = []
    for occurrence in passed:
        for issue in packages(occurrence):
            entry = accepted[note_id(occurrence), issue["affectedPackage"]]
            row = [severity(occurrence), entry.id, entry.package, str(entry.expires), entry.reason]
            if row not in rows:
                rows.append(row)
    for worst, finding, package, expires, reason in rows:
        line = f"{worst} {finding} in {package} accepted until {expires}: {reason}"
        out.write(f"::warning::{one_line(line)}\n")
    if rows and summary:
        with open(summary, "a", encoding="utf-8") as file:
            file.write("## Image scan: findings let through\n\n")
            file.write("| Severity | Finding | Package | Accepted until | Reason |\n")
            file.write("| --- | --- | --- | --- | --- |\n")
            for row in rows:
                cells = [one_line(cell).replace("|", "\\|") for cell in row]
                file.write(f"| {' | '.join(cells)} |\n")
            file.write("\n")


def check(
    fetch: Fetch,
    project: str,
    resource: str,
    wait: float,
    interval: float,
    sleep=time.sleep,
    clock=time.monotonic,
    out=sys.stdout,
    accepted: AcceptedList | None = None,
    today: date | None = None,
    summary: str | None = None,
) -> int:
    """0 when the scan finished with no HIGH or CRITICAL finding but those the list lets through,
    1 otherwise. `today` is the day in UTC, `summary` the file the run's summary is written to."""
    accepted = accepted or {}
    status = wait_for_scan(fetch, project, resource, wait, interval, sleep, clock)
    if status not in FINISHED:
        out.write(f"::error::the image's scan did not finish ({status}); nothing is deployed\n")
        return 1
    found = occurrences(fetch, project, "VULNERABILITY", resource)
    counts = Counter(severity(occurrence) for occurrence in found)
    out.write(
        "scan finished: "
        + (", ".join(f"{n} {s}" for s, n in sorted(counts.items())) or "no vulnerability")
        + "\n"
    )
    today = today or datetime.now(UTC).date()
    stopping, passed, matched = [], [], set()
    for occurrence in blocking(found):
        refused = refusals(occurrence, accepted, today)
        (stopping if refused else passed).append(occurrence)
        matched.update(entry_for(occurrence, issue, accepted) for issue in packages(occurrence))
        if refused:
            line = f"{severity(occurrence)} {occurrence.get('noteName', '')} ({', '.join(refused)})"
            out.write(f"::error::{one_line(line)}\n")
    report(passed, accepted, out, summary)
    for entry in accepted.values():
        if entry not in matched:
            line = f"the entry {entry.id} in {entry.package}, until {entry.expires}, matches no"
            line += " HIGH or CRITICAL finding of this image: remove it"
            out.write(f"::warning::{one_line(line)}\n")
    if stopping:
        out.write(f"{len(stopping)} HIGH or CRITICAL findings: nothing is deployed\n")
        return 1
    return 0


def main(
    argv: list[str] | None = None,
    fetch: Fetch | None = None,
    sleep=time.sleep,
    today: date | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True)
    parser.add_argument("--image", required=True, help="the image by its digest: ...@sha256:...")
    parser.add_argument("--wait", type=float, default=900, help="seconds to wait for the scan")
    parser.add_argument("--interval", type=float, default=20, help="seconds between two looks")
    parser.add_argument("--accepted", help="the list of accepted findings; none without it")
    args = parser.parse_args(argv)
    if "@sha256:" not in args.image:
        sys.stderr.write("--image: the image by its digest (...@sha256:...)\n")
        return 2
    accepted: AcceptedList = {}
    if args.accepted is not None:
        try:
            accepted = load_accepted(args.accepted)
        except BrokenList as error:
            print(f"::error::{one_line(f'{args.accepted}: {error}')}; nothing is deployed")
            return 2
    if fetch is None:
        token = os.environ.get("ACCESS_TOKEN", "")
        if not token:
            sys.stderr.write("ACCESS_TOKEN is empty: gcloud auth print-access-token\n")
            return 2
        fetch = fetch_with(token)
    resource = args.image if args.image.startswith("https://") else f"https://{args.image}"
    return check(
        fetch,
        args.project,
        resource,
        args.wait,
        args.interval,
        sleep,
        out=sys.stdout,
        accepted=accepted,
        today=today,
        summary=os.environ.get("GITHUB_STEP_SUMMARY"),
    )


if __name__ == "__main__":
    sys.exit(main())
