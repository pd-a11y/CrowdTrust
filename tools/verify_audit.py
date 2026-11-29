"""The outsider's check of CrowdTrust's audit trail (system design 4.1.8, figure 4.14), in four
steps, from public data only: the API and any Sepolia JSON-RPC node. No key is needed.

    python tools/verify_audit.py --api https://api.example.org --rpc https://rpc.sepolia.org \\
        --contract 0xYourContract https://x.com/someone/status/1845000000000000000 --day 2026-11-07

Step 1 reads GET /posts/{id}/history and checks the chain of prev_hash; step 2 reads the post's
ScoreRecorded events by its pseudonym, compares their fields, and reports how long after each entry
the block recorded it (and how long a pending entry has waited); step 3 recomputes every closed
entry's hash from the history and the event's vote counts; step 4 rebuilds the Merkle log day by day
from GET /audit/{day}, back to the first anchor, and compares each day's root and count with its
DayRecorded event. The leaves of a removed post's entries are marked erased: they are checked by
their place in the log only, and step 4 prints how many there are on each day and in all, so a
lawful erasure is not taken for tampering. A removed post's own history is 404, so its steps 1 to 3
cannot run: the script then stops with "no history". Entries recorded or waiting more than two hours
after their time are listed as late, which fails no step. The exit status is 0 when every step
passes and 1 otherwise.
"""

import argparse
import json
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from backend.pipeline.verify import (  # noqa: E402
    Finding,
    check_days,
    check_history,
    collect_days,
    late,
    passed,
)
from backend.service.post_id import x_post_id  # noqa: E402

MALAYSIA = timezone(timedelta(hours=8))


def post_id_of(post: str) -> str:
    if post.startswith(("x:", "text:")):
        return post
    found = x_post_id(post)
    if found is None:
        raise SystemExit(f"not an X link or a post id: {post}")
    return found


def api_fetcher(base: str):
    def fetch(path: str) -> dict | None:
        url = base.rstrip("/") + path
        try:
            with urllib.request.urlopen(url, timeout=20) as response:  # noqa: S310
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise SystemExit(f"{url}: HTTP {error.code}") from error

    return fetch


def day_label(day: int) -> str:
    text = str(day)
    return f"{text[:4]}-{text[4:6]}-{text[6:]}"


def yesterday() -> str:
    return (datetime.now(UTC).astimezone(MALAYSIA).date() - timedelta(days=1)).isoformat()


def run(args, fetch=None, reader=None, now=None) -> int:
    """The four steps. `fetch(path)`, `reader` (score_events, day_events) and `now` can be
    injected, so the tests run this against the test client and an in-process chain.
    """
    fetch = fetch or api_fetcher(args.api)
    if reader is None:
        from backend.adapters.ethereum import EthereumChain

        reader = EthereumChain(args.rpc, 0, args.contract, None, args.timeout)
    post_id = post_id_of(args.post)
    history = fetch("/posts/" + urllib.parse.quote(post_id, safe="") + "/history")
    if history is None:
        raise SystemExit(f"no history for {post_id}")
    now = now or datetime.now(UTC)
    findings = check_history(history, reader.score_events(history["post_key"]), now)
    day = args.day or yesterday()
    days = collect_days(lambda d: fetch(f"/audit/{d}"), day)
    if days:
        day_events = {day_label(e["day"]): e for e in reader.day_events()}
        findings += check_days(days, day_events)
    else:
        findings.append(Finding(4, False, f"{day}: no anchor; the day is not closed yet"))
    for finding in findings:
        mark = "ok  " if finding.ok else "FAIL"
        sys.stdout.write(f"step {finding.step} {mark} {finding.detail}\n")
    for finding in late(findings):
        sys.stdout.write(f"late: {finding.detail}\n")
    ok = passed(findings)
    sys.stdout.write("PASS: every step checks out\n" if ok else "FAIL: see the steps above\n")
    return 0 if ok else 1


def main(argv=None, fetch=None, reader=None, now=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("post", help="an X link, or a post id such as x:1845000000000000000")
    parser.add_argument("--api", required=fetch is None, help="the API's base URL")
    parser.add_argument("--rpc", required=reader is None, help="a Sepolia JSON-RPC URL")
    parser.add_argument("--contract", required=reader is None, help="the CrowdTrustAudit address")
    parser.add_argument(
        "--day", help="the last day to check, YYYY-MM-DD in Asia/Kuala_Lumpur; default yesterday"
    )
    parser.add_argument("--timeout", type=float, default=20.0, help="seconds per RPC call")
    return run(parser.parse_args(argv), fetch, reader, now)


if __name__ == "__main__":
    sys.exit(main())
