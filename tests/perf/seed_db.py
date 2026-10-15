"""Fill the benchmark test database with synthetic QTrust data of production size.

QTrust's response time grows with the number of stored tweets, so the test database
must hold as many rows as the shared QTrust database did (191 tweets, about 78 users).
The data is synthetic: no real users, no real posts.

This script replaces everything under qtrust/ in the TEST project. It refuses to run on a
database that holds QTrust data it did not create, so the shared QTrust project is safe.

Usage (QTrust's Python 3.12 environment, from the repository root):
    python -B tests/perf/seed_db.py                  # 191 tweets, 77 users + bench_voter
    python -B tests/perf/seed_db.py --tweets 400     # a larger table, for the size sweep
    python -B tests/perf/seed_db.py --status         # show what is there, change nothing
"""

from __future__ import annotations

import argparse
import datetime as dt
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib  # noqa: E402

GMT8 = dt.timezone(dt.timedelta(hours=8))
MODEL_NAME = "Quantum 4 Input 4 Output Model"
VOTER = "bench_voter"


def build_seed(n_tweets: int, n_users: int, today: dt.date, seed: int = 7) -> dict:
    """Return the qtrust/ subtree: tweets, user_votes and blockchain placeholders.

    Keys follow QTrust's formats (TWEET_ID_YYYYMMDDNNNN, USER_ID_NNNN). All tweet dates are
    before today, so the first tweet QTrust adds today gets the suffix 0001.
    """
    rng = random.Random(seed)
    start = today - dt.timedelta(days=270)
    days = sorted(rng.sample(range(260), k=min(n_tweets, 260))) if n_tweets else []
    per_day: dict[int, int] = {}
    tweet_keys = []
    for i in range(n_tweets):
        day = days[i % len(days)]
        per_day[day] = per_day.get(day, 0) + 1
        date = start + dt.timedelta(days=day)
        tweet_keys.append(f"TWEET_ID_{date:%Y%m%d}{per_day[day]:04d}")
    tweet_keys.sort()

    users = {f"USER_ID_{i:04d}": {"username": f"bench_user_{i:03d}"} for i in range(1, n_users + 1)}
    real = dict.fromkeys(tweet_keys, 0)
    fake = dict.fromkeys(tweet_keys, 0)
    for entry in users.values():
        for key in rng.sample(tweet_keys, k=min(len(tweet_keys), rng.randint(0, 5))):
            vote = rng.choice(("Real", "Fake"))
            entry[key] = vote
            (real if vote == "Real" else fake)[key] += 1
    users[f"USER_ID_{n_users + 1:04d}"] = {"username": VOTER}

    user_ids = list(users)
    tweets, chain = {}, {}
    for n, key in enumerate(tweet_keys):
        stamp = dt.datetime.strptime(key[9:17], "%Y%m%d").replace(hour=12, tzinfo=GMT8)
        tweets[key] = {
            "url_link": f"https://x.com/bench_seed/status/{9_000_000_000_000_000_000 + n}",
            "ai_index": round(rng.uniform(1, 99), 2),
            "vote_real_count": real[key],
            "vote_fake_count": fake[key],
            "evaluated_with": MODEL_NAME,
            "inserted_at": stamp.isoformat(),
            "submitted_by": rng.choice(user_ids),
        }
        chain[key] = {"latest_record_hash": "", "latest_tx_hash": "", "latest_height": ""}
    return {"tweets": tweets, "user_votes": users, "blockchain": chain}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tweets", type=int, default=191, help="number of stored tweets")
    parser.add_argument("--users", type=int, default=77, help="number of users besides bench_voter")
    parser.add_argument("--status", action="store_true", help="only report the current contents")
    args = parser.parse_args()

    from firebase_admin import db

    benchlib.init_firebase(benchlib.load_config())
    marker = benchlib.read_marker()
    tweets = db.reference("qtrust/tweets").get(shallow=True) or {}
    ours = isinstance(marker, dict) and marker.get("owner") == benchlib.MARKER_OWNER
    if args.status:
        print(f"Benchmark marker: {'yes' if ours else 'no'}; tweets stored: {len(tweets)}")
        return 0
    if tweets and not ours:
        raise benchlib.BenchError(
            "This database already holds QTrust data that seed_db.py did not create. "
            "Refusing to overwrite it: check that .env points to the benchmark test project."
        )

    today = dt.datetime.now(GMT8).date()
    tree = build_seed(args.tweets, args.users, today)
    tree["_bench_marker"] = {
        "owner": benchlib.MARKER_OWNER,
        "tweets": args.tweets,
        "users": args.users + 1,
        "seeded_at": dt.datetime.now(GMT8).isoformat(timespec="seconds"),
    }
    db.reference("qtrust").set(tree)
    print(f"Seeded {args.tweets} tweets and {args.users + 1} users (including {VOTER}).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except benchlib.BenchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
