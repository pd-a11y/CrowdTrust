\# ml/splits: how every split is stored



A split is a list of IDs, never text. Raw datasets stay outside Git (`ml/data/` is ignored).

Every split is made by a script in `ml/scripts/`, and the script proves that nothing is

shared between training and test.



\## Splits in this folder



| Folder | Dataset and unit | Kept together | Files | Made by |

|---|---|---|---|---|

| `truthseeker-qtrust-random` | TruthSeeker, tweet (CSV row) | nothing (QTrust's own random split, kept as the baseline) | `meta.json`, `test\_rows.txt` | `ml/eval/qtrust\_accuracy.py` |

| `truthseeker-claim-grouped` | TruthSeeker, tweet (CSV row) | claim (`statement` column) | `meta.json`, `test\_rows.txt` | `make\_truthseeker\_claim\_split.py` |

| `pheme-leave-one-event-out` | PHEME rumour thread (source tweet ID) | event | `meta.json`, `threads.csv`, `test\_ids\_<event>.txt` | `make\_pheme\_leave\_one\_event\_out.py` |

| `liar-claim-grouped` | LIAR statement (statement ID) | statement text | `meta.json`, `statements.csv`, `test\_ids.txt` | `make\_liar\_claim\_split.py` |



\## Sizes



| Folder | Rows or threads | Train | Test |

|---|---|---|---|

| `truthseeker-qtrust-random` | 134,194 rows | 107,355 | 26,839 |

| `truthseeker-claim-grouped` | 134,194 rows, 1,058 claims | 107,355 rows, 846 claims | 26,839 rows, 212 claims |

| `pheme-leave-one-event-out` | 1,705 usable threads, 9 events | all other events | one event per fold |

| `liar-claim-grouped` | 12,836 rows read, 9 removed | 10,269 | 1,279 (valid: 1,279) |



\## Notes on each split



\*\*truthseeker-claim-grouped.\*\* Source: `Truth\_Seeker\_DS\_With\_TimeStamps.csv`, 134,203 rows,

of which 134,194 remain after QTrust's cleaning (rows without a timestamp are dropped). The

tweets belong to 1,058 claims (the `statement` column), about 127 tweets per claim on average

(from 1 to 499), and every claim has exactly one label. The split keeps each claim whole:

846 claims (107,355 tweets) for training and 212 claims (26,839 tweets) for test, with the same

label share (51.4% true) on both sides. In QTrust's own random split every test claim also

appears in training. IDs are 0-based CSV data rows, header excluded.



\*\*pheme-leave-one-event-out.\*\* PHEME veracity release: 9 events, 2,402 rumour threads. Only

threads labelled true or false are used (1,705). The 697 unverified threads and all

non-rumour threads are left out. Each fold holds out one event. Four events have at least 30

threads of each class (Charlie Hebdo, Germanwings, Ottawa shooting, Sydney siege) and are

marked `reportable` in `meta.json`. The other five are too small or have one class, and they

stay in training.



\*\*liar-claim-grouped.\*\* LIAR official train, valid and test files, 12,836 statements. Rows

whose text already appears in an earlier file are removed: 9 rows (5 from valid, 4 from

test), so 12,827 remain. The six original labels are kept.



\## Rules for every split



1\. One folder per split: `ml/splits/<dataset>-<method>/`. The script goes in `ml/scripts/`.

2\. IDs, labels and counts only. No tweet or statement text, no user data. Keep every file

&#x20;  small: the CI limit is 5 MB per file.

3\. Decide the group that must not be shared (claim, event, thread, source) before you split,

&#x20;  and split on groups, never on single rows.

4\. If the dataset ships with an official split, keep it and only remove the rows that leak.

&#x20;  LIAR is the example: a row is removed when its text already occurs in an earlier file.

5\. If the split is random, fix the seed and record it. Splits that are not random say so.

6\. The script must stop with an error when a group is on both sides, and print the result

&#x20;  (for example `Shared claims between train and test: 0`).

7\. Reuse the model's own cleaning, so row numbers match. TruthSeeker row numbers are 0-based

&#x20;  data rows of the CSV, header excluded.

8\. Run `ruff format ml/scripts` and `ruff check ml/scripts` before you commit, then open a

&#x20;  pull request and wait for CI.



\## What `meta.json` must contain



| Field | Meaning |

|---|---|

| `source` and `source\_url` or `doi` | where the data came from |

| `id\_definition` | what the IDs are, and how rows are numbered |

| `grouping` | what is kept together |

| `method` | how the split was made |

| `random\_state` | the seed, or a note that the split is not random |

| counts | train and test sizes, or rows per file |

| excluded rows | how many, and why (without text) |

| shared groups between train and test | must be 0 |

| `sha256` of the source file, or the package versions | so the split can be reproduced |



\## ID files



\- `test\_rows.txt` and `test\_ids.txt`: one ID per line. Training is every other usable row.

\- `.csv` tables have a header and list every usable ID with its split or event and its label.

\- Keep the dataset's own labels. Mapping them to real or fake is done at evaluation.

\- Records that cannot be used (for example unverified PHEME rumours) are left out and counted

&#x20; in `meta.json`.



\## Adding CheckThat! 2022 Task 1B and the non-news set



1\. Use the tweet ID as the ID. Name the folder `ml/splits/<dataset>-<method>/`.

2\. If the data already has train, dev and test files, keep them. Check overlap by ID and by

&#x20;  normalised text (lower-case, whitespace collapsed), and remove the overlapping rows from the

&#x20;  later file, as in `make\_liar\_claim\_split.py`.

3\. If you build a set yourself, choose the group first (for example the account or the source

&#x20;  article) and split on it.

4\. Write `meta.json` with the fields above, and make the script print the overlap check.

