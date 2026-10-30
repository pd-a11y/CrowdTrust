"""Claim-grouped split of TruthSeeker (CrowdTrust milestone 004).

QTrust split the data at random, so 100% of the test claims also appeared in
training. This script keeps every tweet of a claim (the `statement` column)
on one side of the split and checks that no claim is shared.

Row numbers are 0-based data rows of the CSV (header excluded), the same
numbering as ml/splits/truthseeker-qtrust-random/. No tweet text is written.

Usage (from the repository root, with the QTrust .venv active):
    python ml/scripts/make_truthseeker_claim_split.py ^
        --csv baseline/qtrust/extension/Truth_Seeker_DS_With_TimeStamps.csv
"""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.model_selection import StratifiedGroupKFold

QTRUST_ROWS_AFTER_CLEANING = 134194
QTRUST_CLAIMS = 1058


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"CHECK FAILED: {message}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, help="Truth_Seeker_DS_With_TimeStamps.csv")
    parser.add_argument("--out", default="ml/splits/truthseeker-claim-grouped")
    parser.add_argument("--test-size", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    csv_path = Path(args.csv)
    raw = pd.read_csv(csv_path, low_memory=False)

    # QTrust's preprocess.py keeps tweet, target and timestamp, cleans the text
    # (a missing tweet becomes "", so it is not dropped) and calls dropna().
    # Only a missing timestamp removes a row. The pandas index stays the
    # original 0-based CSV data row.
    kept = raw.loc[raw["timestamp"].notna()]
    print(f"CSV rows: {len(raw)}, kept after QTrust cleaning: {len(kept)}")
    if len(kept) != QTRUST_ROWS_AFTER_CLEANING:
        print("Missing values per column:")
        print(raw[["tweet", "target", "timestamp", "statement"]].isna().sum())
        raise SystemExit(
            f"Expected {QTRUST_ROWS_AFTER_CLEANING} rows after cleaning, got {len(kept)}. "
            "Stop and check QTrust's cleaning before using this split."
        )
    check(not kept["statement"].isna().any(), "some kept rows have no statement")

    groups = kept["statement"].astype(str).str.strip()
    print(
        f"Claims (raw statement): {kept['statement'].nunique()}, "
        f"after stripping spaces: {groups.nunique()} (QTrust report: {QTRUST_CLAIMS})"
    )

    # Every claim has exactly one label, and claim sizes range from 1 to ~500 tweets.
    # StratifiedGroupKFold keeps each claim whole and balances labels and row counts,
    # so a plain 20% split of claims cannot end up far from 20% of the rows.
    n_splits = round(1 / args.test_size)
    check(
        n_splits >= 2 and abs(1 / n_splits - args.test_size) < 0.01,
        "--test-size must be about 1/N for a whole number N (0.2 means 5 folds)",
    )
    labels = kept["target"].astype(int)  # same label rule as QTrust: 1 if x else 0
    splitter = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=args.seed)
    train_pos, test_pos = next(splitter.split(kept, labels, groups=groups))
    train_rows = kept.index[train_pos].to_numpy()
    test_rows = kept.index[test_pos].to_numpy()
    train_claims = set(groups.iloc[train_pos])
    test_claims = set(groups.iloc[test_pos])

    # Zero-overlap checks
    check(train_claims.isdisjoint(test_claims), "a claim appears in both train and test")
    check(set(train_rows).isdisjoint(set(test_rows)), "a row appears in both train and test")
    check(len(train_rows) + len(test_rows) == len(kept), "rows are missing from the split")

    print(
        f"Train rows: {len(train_rows)}, test rows: {len(test_rows)} "
        f"({len(test_rows) / len(kept):.1%} of rows)"
    )
    print(f"Train claims: {len(train_claims)}, test claims: {len(test_claims)}")
    print("Shared claims between train and test: 0")
    for name, rows in (("train", train_rows), ("test", test_rows)):
        share = kept.loc[rows, "target"].astype(str).value_counts(normalize=True).round(3)
        print(f"Label share in {name} (target column): {share.to_dict()}")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "test_rows.txt").write_text(
        "\n".join(str(int(row)) for row in sorted(test_rows)) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    meta = {
        "source": csv_path.name,
        "csv_sha256": sha256_of(csv_path),
        "rows_after_cleaning": int(len(kept)),
        "n_train": int(len(train_rows)),
        "n_test": int(len(test_rows)),
        "test_size_requested": args.test_size,
        "test_row_fraction": round(len(test_rows) / len(kept), 4),
        "grouping": "statement (claim), whitespace stripped",
        "method": f"sklearn StratifiedGroupKFold, first of {n_splits} folds, claim-stratified",
        "claims_total": int(groups.nunique()),
        "claims_train": len(train_claims),
        "claims_test": len(test_claims),
        "shared_claims": 0,
        "random_state": args.seed,
        "row_numbering": "0-based data rows of the CSV, header excluded",
        "versions": {
            "scikit-learn": sklearn.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
        },
    }
    (out_dir / "meta.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"Saved test_rows.txt and meta.json to {out_dir}")


if __name__ == "__main__":
    main()
