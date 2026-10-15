"""Unit tests for the pure parts of the QTrust benchmark: no Firebase, network or TensorFlow."""

import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchlib  # noqa: E402
import report  # noqa: E402
import seed_db  # noqa: E402


def test_parse_env_file_handles_comments_quotes_and_export():
    text = '# comment\n\nQTRUST_PROJECT_ID=demo\nexport QTRUST_DIR="baseline/x"\nBROKEN LINE\n'
    assert benchlib.parse_env_file(text) == {
        "QTRUST_PROJECT_ID": "demo",
        "QTRUST_DIR": "baseline/x",
    }


def test_percentile_matches_linear_interpolation():
    values = [4.0, 1.0, 3.0, 2.0]
    assert benchlib.percentile(values, 50) == pytest.approx(2.5)
    assert benchlib.percentile(values, 25) == pytest.approx(1.75)
    assert benchlib.summarize(values)["n"] == 4


@pytest.mark.parametrize("n_tweets", [0, 191, 400])
def test_seed_follows_qtrust_key_formats(n_tweets):
    today = dt.date(2026, 10, 15)
    tree = seed_db.build_seed(n_tweets, 77, today)
    keys = list(tree["tweets"])
    assert len(keys) == len(set(keys)) == n_tweets
    assert keys == sorted(keys)
    assert all(k.startswith("TWEET_ID_") and len(k) == 21 for k in keys)
    assert all(k[9:17] < f"{today:%Y%m%d}" for k in keys)
    assert set(tree["blockchain"]) == set(keys)
    usernames = [u["username"] for u in tree["user_votes"].values()]
    assert usernames.count(seed_db.VOTER) == 1 and len(usernames) == 78


def test_seed_vote_counts_match_user_votes():
    tree = seed_db.build_seed(191, 77, dt.date(2026, 10, 15))
    for key, tweet in tree["tweets"].items():
        votes = [entry.get(key) for entry in tree["user_votes"].values()]
        assert tweet["vote_real_count"] == votes.count("Real")
        assert tweet["vote_fake_count"] == votes.count("Fake")


def test_analyse_run_counts_each_span_once():
    spans = [
        {
            "run": "r",
            "id": 1,
            "parent": None,
            "name": "route /send-alert",
            "kind": "route",
            "dur": 10.0,
        },
        {
            "run": "r",
            "id": 2,
            "parent": 1,
            "name": "firebase_tweet_db.add_url_to_database",
            "kind": "func",
            "dur": 6.0,
        },
        {"run": "r", "id": 3, "parent": 2, "name": "rtdb.get", "kind": "db", "dur": 4.0},
        {
            "run": "r",
            "id": 4,
            "parent": 3,
            "name": "http",
            "kind": "http",
            "target": "firebase-rtdb",
            "dur": 3.5,
            "bytes": 1_000_000,
        },
        {
            "run": "r",
            "id": 5,
            "parent": 1,
            "name": "http",
            "kind": "http",
            "target": "x-oembed",
            "dur": 2.0,
        },
        {"run": "r", "id": 6, "parent": 1, "name": "keras.predict", "kind": "model", "dur": 1.0},
        {"run": "r", "kind": "meta", "status": 200},
    ]
    result = report.analyse_run(spans)
    cats = result["categories"]
    assert cats["Firebase database"] == pytest.approx(4.0)
    assert cats["X oEmbed requests"] == pytest.approx(2.0)
    assert cats["Model prediction"] == pytest.approx(1.0)
    assert cats["Other Python (logging, parsing)"] == pytest.approx(3.0)
    assert sum(cats.values()) == pytest.approx(result["server_s"])
    assert result["counts"] == {
        "oembed_calls": 1,
        "db_reads": 1,
        "db_writes": 0,
        "db_mb": pytest.approx(1.0),
    }
