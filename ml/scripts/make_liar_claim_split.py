"""Claim-grouped split of LIAR (CrowdTrust milestone 004).

Source: Wang (2017), "Liar, Liar Pants on Fire", ACL, liar_dataset.zip with train.tsv,
valid.tsv and test.tsv (no header; column 0 is the statement id, 1 the label, 2 the text).

Every LIAR row is one statement, so the official split already separates claims, except
where the same statement text occurs in more than one file. This script keeps the official
split, so results stay comparable with the literature, and removes every row whose text
(lower-cased, whitespace collapsed) already occurs in an earlier file. The order of
priority is train, then valid, then test. It then checks that no statement text is shared
between the three files. Nothing is random. No statement text is written.

The six original labels are kept. How they map to real versus fake is decided at
evaluation time.

Usage (from the repository root, with the QTrust .venv active):
    python ml/scripts/make_liar_claim_split.py --root %USERPROFILE%/data/liar
"""

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

SPLITS = ("train", "valid", "test")
SOURCE_URL = "https://www.cs.ucsb.edu/~william/data/liar_dataset.zip"


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"CHECK FAILED: {message}")


def normalise(text: str) -> str:
    return " ".join(text.lower().split())


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_split(path: Path) -> list[tuple[str, str, str]]:
    """Return (statement id, label, statement text) for every row of one TSV file."""
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        rows = [(row[0], row[1], row[2]) for row in reader if len(row) >= 3]
    check(len(rows) > 0, f"{path} has no rows")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="folder with train.tsv, valid.tsv, test.tsv")
    parser.add_argument("--out", default="ml/splits/liar-claim-grouped")
    args = parser.parse_args()

    root = Path(args.root)
    rows = {split: read_split(root / f"{split}.tsv") for split in SPLITS}
    all_ids = [row[0] for split in SPLITS for row in rows[split]]
    check(len(all_ids) == len(set(all_ids)), "a statement id appears more than once")
    total = len(all_ids)
    print("Rows per file:", {split: len(rows[split]) for split in SPLITS})

    owner_of: dict[str, str] = {}  # normalised text -> earlier split that holds it
    kept: dict[str, list[tuple[str, str]]] = {split: [] for split in SPLITS}
    excluded: list[dict[str, str]] = []
    for split in SPLITS:
        texts_here: set[str] = set()
        for statement_id, label, text in rows[split]:
            key = normalise(text)
            owner = owner_of.get(key)
            if owner is None:
                kept[split].append((statement_id, label))
            else:
                reason = f"same statement text also in {owner}"
                excluded.append({"id": statement_id, "split": split, "reason": reason})
            texts_here.add(key)
        for key in texts_here:
            owner_of.setdefault(key, split)

    # Zero-overlap checks: no statement text is shared between two files
    kept_ids = {split: {i for i, _ in kept[split]} for split in SPLITS}
    kept_texts = {
        split: {normalise(text) for i, _, text in rows[split] if i in kept_ids[split]}
        for split in SPLITS
    }
    for first, second in (("train", "valid"), ("train", "test"), ("valid", "test")):
        shared = kept_texts[first] & kept_texts[second]
        check(not shared, f"{len(shared)} statement texts are shared by {first} and {second}")
    kept_total = sum(len(kept[split]) for split in SPLITS)
    check(kept_total + len(excluded) == total, "rows are missing from the split")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "statements.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["id", "split", "label"])
        for split in SPLITS:
            for statement_id, label in kept[split]:
                writer.writerow([statement_id, split, label])
    (out_dir / "test_ids.txt").write_text(
        "\n".join(statement_id for statement_id, _ in kept["test"]) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    labels = {split: dict(Counter(label for _, label in kept[split])) for split in SPLITS}
    meta = {
        "source": "LIAR (Wang, 2017), official train/valid/test files",
        "source_url": SOURCE_URL,
        "id_definition": "first column of the TSV (statement id, for example 2635.json)",
        "method": "official split kept; rows whose text is already in an earlier file removed",
        "priority": "train, then valid, then test",
        "text_normalisation": "lower-case, whitespace collapsed",
        "labels": "six original labels kept; mapping to real or fake is done at evaluation",
        "files": {
            split: {
                "sha256": sha256_of(root / f"{split}.tsv"),
                "rows_original": len(rows[split]),
                "rows_kept": len(kept[split]),
            }
            for split in SPLITS
        },
        "n_excluded": len(excluded),
        "excluded": excluded,
        "label_counts_kept": labels,
        "shared_statement_texts_between_splits": 0,
    }
    (out_dir / "meta.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    for split in SPLITS:
        print(f"  {split:<6} kept {len(kept[split]):>6} of {len(rows[split]):>6}  {labels[split]}")
    print(f"Excluded {len(excluded)} rows. Shared statement texts between files: 0.")
    print(f"Saved statements.csv, test_ids.txt and meta.json to {out_dir}")


if __name__ == "__main__":
    main()
