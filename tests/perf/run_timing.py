"""Time QTrust's backend the way its extension calls it.

Scenarios, for each post in posts.txt:
  cold  a post QTrust has never seen: scrape, store, run the model, report (POST /send-alert)
  warm  the same post again: the stored AI index is reused (POST /send-alert)
  vote  a Real vote by bench_voter (POST /send-real-vote)
Before each cold check and after each post, the post's records are removed from the test
database, so every cold check sees the same number of stored rows.

Usage (QTrust's Python 3.12 environment, from the repository root):
    python -B tests/perf/run_timing.py --check-posts --session <session>   # which posts X can serve
    python -B tests/perf/run_timing.py --session <session> --repeats 3     # needs qtrust_server.py
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import uuid
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib  # noqa: E402

HERE = Path(__file__).resolve().parent
OEMBED = "https://publish.twitter.com/oembed"


def read_posts(path: Path) -> list[str]:
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def check_posts(posts: list[str], out_csv: Path) -> list[dict]:
    """Ask X's oEmbed endpoint once per post, as QTrust does, and record which posts it serves."""
    rows = []
    for url in posts:
        start = time.perf_counter()
        row = {"url": url, "readable": False, "status": "", "author": "", "seconds": ""}
        try:
            response = requests.get(OEMBED, params={"url": url}, timeout=20)
            row["status"] = response.status_code
            data = response.json() if response.status_code == 200 else {}
            row["readable"] = bool(data.get("html"))
            row["author"] = data.get("author_name", "")
        except (requests.RequestException, ValueError) as exc:
            row["status"] = type(exc).__name__
        row["seconds"] = round(time.perf_counter() - start, 3)
        rows.append(row)
        print(f"{'ok  ' if row['readable'] else 'FAIL'} {row['status']!s:>4}  {url}")
        time.sleep(1)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def readable_posts(posts: list[str], checked_csv: Path) -> list[str]:
    if not checked_csv.is_file():
        return posts
    with checked_csv.open(encoding="utf-8") as handle:
        ok = {row["url"] for row in csv.DictReader(handle) if row["readable"] == "True"}
    return [url for url in posts if url in ok]


def remove_post(url: str) -> int:
    """Delete a post's tweet, blockchain and vote records from the TEST database."""
    from firebase_admin import db

    tweets = db.reference("qtrust/tweets").get() or {}
    keys = [
        key
        for key, entry in tweets.items()
        if isinstance(entry, dict) and entry.get("url_link") == url
    ]
    for key in keys:
        db.reference(f"qtrust/tweets/{key}").delete()
        db.reference(f"qtrust/blockchain/{key}").delete()
    if keys:
        users = db.reference("qtrust/user_votes").get() or {}
        for user_id, entry in users.items():
            for key in keys:
                if isinstance(entry, dict) and key in entry:
                    db.reference(f"qtrust/user_votes/{user_id}/{key}").delete()
    return len(keys)


def wait_ready(base_url: str, timeout: float) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if requests.get(f"{base_url}/__bench/health", timeout=5).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(3)
    raise benchlib.BenchError(
        f"The QTrust benchmark server did not answer at {base_url} within {timeout:.0f} s."
    )


def call(base_url: str, path: str, payload: dict, run_id: str) -> tuple[int | str, float, dict]:
    start = time.perf_counter()
    try:
        response = requests.post(
            base_url + path, json=payload, headers={"X-Bench-Run": run_id}, timeout=1800
        )
        status: int | str = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = {}
    except requests.RequestException as exc:
        status, body = type(exc).__name__, {}
    return status, time.perf_counter() - start, body


def main() -> int:
    parser = argparse.ArgumentParser(description="Time QTrust's backend.")
    parser.add_argument("--session", required=True, help="session folder for the results")
    parser.add_argument("--posts", default=str(HERE / "posts.txt"))
    parser.add_argument(
        "--check-posts", action="store_true", help="only check which posts X serves"
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    parser.add_argument("--scenarios", default="cold,warm,vote")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--limit-posts", type=int, default=0, help="use only the first N posts")
    parser.add_argument("--label", default="main", help="name for this batch, e.g. db191")
    parser.add_argument("--pause", type=float, default=2.0, help="seconds between requests")
    parser.add_argument("--wait", type=float, default=900, help="seconds to wait for the server")
    args = parser.parse_args()

    session = Path(args.session).resolve()
    checked = session / "posts_checked.csv"
    posts = read_posts(Path(args.posts))
    if args.check_posts:
        rows = check_posts(posts, checked)
        print(f"{sum(r['readable'] for r in rows)} of {len(rows)} posts readable -> {checked}")
        return 0

    posts = readable_posts(posts, checked)
    if args.limit_posts:
        posts = posts[: args.limit_posts]
    if not posts:
        raise benchlib.BenchError("No readable posts. Run with --check-posts and fix posts.txt.")
    scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()]

    benchlib.init_firebase(benchlib.load_config())
    marker = benchlib.require_marker()
    wait_ready(args.base_url, args.wait)
    out = session / "raw" / "client.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)

    def record(scenario: str, post: int, rep: int, path: str, payload: dict) -> None:
        run_id = f"{args.label}-{scenario}-p{post}-r{rep}-{uuid.uuid4().hex[:6]}"
        status, seconds, body = call(args.base_url, path, payload, run_id)
        line = {
            "run": run_id,
            "label": args.label,
            "scenario": scenario,
            "post": post,
            "rep": rep,
            "db_rows": marker.get("tweets"),
            "client_s": round(seconds, 4),
            "status": status,
            "trust_index": body.get("trust_index"),
            "ai_index": body.get("ai_index"),
            "details_missing": "details missing" in str(body.get("message", "")),
        }
        with out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line) + "\n")
        print(
            f"{args.label:>8} {scenario:<5} post {post} rep {rep}: "
            f"{seconds:7.2f} s  status {status}"
        )
        time.sleep(args.pause)

    for rep in range(1, args.repeats + 1):
        for index, url in enumerate(posts, start=1):
            check = {"url": url, "username": "bench_voter"}
            remove_post(url)
            if "cold" in scenarios:
                record("cold", index, rep, "/send-alert", check)
            elif "warm" in scenarios or "vote" in scenarios:
                call(args.base_url, "/send-alert", check, f"{args.label}-prime-p{index}-r{rep}")
            if "warm" in scenarios:
                record("warm", index, rep, "/send-alert", check)
            if "vote" in scenarios:
                record("vote", index, rep, "/send-real-vote", check)
            remove_post(url)
    print(f"Done. Results appended to {out}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except benchlib.BenchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
