#!/usr/bin/env python3
"""CD, between the push of the image and the first revision (system design 4.3, appendix D): the
image's vulnerability scan by Artifact Analysis, which stops the deployment on a HIGH or CRITICAL
finding, so such an image never runs.

    python .github/scripts/image_scan.py --project <project id> \\
        --image <region>-docker.pkg.dev/<project>/<repository>/api@sha256:<digest> [--wait 900]

The access token is read from the environment variable ACCESS_TOKEN (gcloud auth
print-access-token). The scan starts by itself when the image is pushed and runs on its own time,
so the script first waits, at most --wait seconds, until the image's DISCOVERY occurrence says the
analysis finished (FINISHED_SUCCESS or COMPLETE); a failed or unsupported scan, or no result in
time, stops the deployment too. Then it reads the image's VULNERABILITY occurrences and counts
them by severity: the distribution's own (effectiveSeverity) where there is one, the
vulnerability's (severity) otherwise.

Both reads are the Container Analysis API's occurrences list, filtered by kind and by the image's
resource URL (https:// and the image by its digest).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable

API = "https://containeranalysis.googleapis.com/v1"
FINISHED = {"FINISHED_SUCCESS", "COMPLETE"}
FAILED = {"FINISHED_FAILED", "FINISHED_UNSUPPORTED"}
BLOCKING = ("CRITICAL", "HIGH")
# The response of one GET: a URL in, the decoded JSON out.
Fetch = Callable[[str], dict]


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
    """The findings that stop the deployment."""
    return [occurrence for occurrence in found if severity(occurrence) in BLOCKING]


def check(
    fetch: Fetch,
    project: str,
    resource: str,
    wait: float,
    interval: float,
    sleep=time.sleep,
    clock=time.monotonic,
    out=sys.stdout,
) -> int:
    """0 when the scan finished with no HIGH or CRITICAL finding, 1 otherwise."""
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
    stopping = blocking(found)
    for occurrence in stopping:
        out.write(f"::error::{severity(occurrence)} {occurrence.get('noteName', '')}\n")
    if stopping:
        out.write(f"{len(stopping)} HIGH or CRITICAL findings: nothing is deployed\n")
        return 1
    return 0


def main(argv: list[str] | None = None, fetch: Fetch | None = None, sleep=time.sleep) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True)
    parser.add_argument("--image", required=True, help="the image by its digest: ...@sha256:...")
    parser.add_argument("--wait", type=float, default=900, help="seconds to wait for the scan")
    parser.add_argument("--interval", type=float, default=20, help="seconds between two looks")
    args = parser.parse_args(argv)
    if "@sha256:" not in args.image:
        sys.stderr.write("--image: the image by its digest (...@sha256:...)\n")
        return 2
    if fetch is None:
        token = os.environ.get("ACCESS_TOKEN", "")
        if not token:
            sys.stderr.write("ACCESS_TOKEN is empty: gcloud auth print-access-token\n")
            return 2
        fetch = fetch_with(token)
    resource = args.image if args.image.startswith("https://") else f"https://{args.image}"
    return check(fetch, args.project, resource, args.wait, args.interval, sleep)


if __name__ == "__main__":
    sys.exit(main())
