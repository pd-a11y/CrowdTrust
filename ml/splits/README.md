# ml/splits: how every split is stored

A split is a list of IDs, never text. Raw datasets stay outside Git (`ml/data/` is ignored).
Every split is made by a script in `ml/scripts/`, and the script proves that nothing is
shared between training and test.

## Splits in this folder

| Folder | Dataset and unit | Kept together | Files | Made by |
|---|---|---|---|---|
| `truthseeker-qtrust-random` | TruthSeeker, tweet (CSV row) | nothing (QTrust's own random split, kept as the baseline) | `meta.json`, `test_rows.txt` | `ml/eval/qtrust_accuracy.py` |
| `truthseeker-claim-grouped` | TruthSeeker, tweet (CSV row) | claim (`statement` column) | `meta.json`, `test_rows.txt` | `make_truthseeker_claim_split.py` |
| `pheme-leave-one-event-out` | PHEME rumour thread (source tweet ID) | event | `meta.json`, `threads.csv`, `test_ids_<event>.txt` | `make_pheme_leave_one_event_out.py` |
| `liar-claim-grouped` | LIAR statement (statement ID) | statement text | `meta.json`, `statements.csv`, `test_ids.txt` | `make_liar_claim_split.py` |

## Rules for every split

1. One folder per split: `ml/splits/<dataset>-<method>/`. The script goes in `ml/scripts/`.
2. IDs, labels and counts only. No tweet or statement text, no user data. Keep every file
   small: the CI limit is 5 MB per file.
3. Decide the group that must not be shared (claim, event, thread, source) before you split,
   and split on groups, never on single rows.
4. If the dataset ships with an official split, keep it and only remove the rows that leak.
   LIAR is the example: a row is removed when its text already occurs in an earlier file.
5. If the split is random, fix the seed and record it. Splits that are not random say so.
6. The script must stop with an error when a group is on both sides, and print the result
   (for example `Shared claims between train and test: 0`).
7. Reuse the model's own cleaning, so row numbers match. TruthSeeker row numbers are 0-based
   data rows of the CSV, header excluded.
8. Run `ruff format ml/scripts` and `ruff check ml/scripts` before you commit, then open a
   pull request and wait for CI.

## What `meta.json` must contain

| Field | Meaning |
|---|---|
| `source` and `source_url` or `doi` | where the data came from |
| `id_definition` | what the IDs are, and how rows are numbered |
| `grouping` | what is kept together |
| `method` | how the split was made |
| `random_state` | the seed, or a note that the split is not random |
| counts | train and test sizes, or rows per file |
| excluded rows | how many, and why (without text) |
| shared groups between train and test | must be 0 |
| `sha256` of the source file, or the package versions | so the split can be reproduced |

## ID files

- `test_rows.txt` and `test_ids.txt`: one ID per line. Training is every other usable row.
- `.csv` tables have a header and list every usable ID with its split or event and its label.
- Keep the dataset's own labels. Mapping them to real or fake is done at evaluation.
- Records that cannot be used (for example unverified PHEME rumours) are left out and counted
  in `meta.json`.

## Adding CheckThat! 2022 Task 1B and the non-news set

1. Use the tweet ID as the ID. Name the folder `ml/splits/<dataset>-<method>/`.
2. If the data already has train, dev and test files, keep them. Check overlap by ID and by
   normalised text (lower-case, whitespace collapsed), and remove the overlapping rows from the
   later file, as in `make_liar_claim_split.py`.
3. If you build a set yourself, choose the group first (for example the account or the source
   article) and split on it.
4. Write `meta.json` with the fields above, and make the script print the overlap check.
