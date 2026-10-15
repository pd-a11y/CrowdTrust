# QTrust baseline

Milestone 001 (19 Oct – 1 Nov 2026): reproduce QTrust and record its scoring time and accuracy, as the reference that CrowdTrust is compared with.

The QTrust Baseline Reproduction Log (11 Oct 2026) showed QTrust running end to end and timed one new tweet at 52.6 s, of which 2.3 s was model prediction. This milestone turns that single run into repeatable measurements.

| Step | What | How | Status |
|---|---|---|---|
| T1 | Time per request: cold, warm and vote, 3 repeats per post | `tests/perf/run_all.ps1` | Done (15 Oct) |
| T2 | Where a cold check spends its time | same run, `cold_breakdown.png` | Done (15 Oct) |
| T3 | Cold-check time against stored tweets (10–400) | same run, `db_size_sweep.png` | Done (15 Oct) |
| T4 | Back-end start-up time and memory | same run | Done (15 Oct) |
| A1 | Accuracy on QTrust's own random split (reported: 98.28%) | `ml/eval/qtrust_accuracy.py` | Done (15 Oct) |
| A2 | Accuracy on claims unseen in training (retrained on a claim-grouped split) | with the Machine Score Lead, after milestone 004 | To do |
| A3 | Accuracy on tweets that disagree with their claim | part of A1 | Done (15 Oct) |

Timing runs on the reference machine of the reproduction log (Windows 11, i5-12500H, 15.6 GB RAM) against a separate test Firebase project in QTrust's region (`asia-southeast1`), never the shared QTrust database.

## Results (15 Oct 2026)

Full outputs: [`tests/perf/results/20261015-122431/`](../../tests/perf/results/20261015-122431/summary.md) and [`ml/eval/results/qtrust-random-split-20261015/`](../../ml/eval/results/qtrust-random-split-20261015/summary.md). The test split is saved in [`ml/splits/truthseeker-qtrust-random/`](../../ml/splits/truthseeker-qtrust-random/).

### Time per request (T1)

Six public X posts, 3 repeats each, 191 stored tweets (QTrust's production size).

| Scenario | n | Median | IQR | p95 |
|---|---|---|---|---|
| Cold (new post) | 18 | 29.2 s | 28.0–32.9 s | 38.9 s |
| Warm (same post again) | 18 | 6.2 s | 6.1–6.4 s | 8.5 s |
| Vote | 18 | 2.1 s | 2.1–2.2 s | 3.3 s |

The slowest runs (posts 4–6 of the third repeat) were slower in all three scenarios at once, including votes, which barely use the network; this points to a period of higher network or database latency rather than to QTrust.

### Where a cold check spends its time (T2)

| Part | Median | Share | Reproduction log (1 run) |
|---|---|---|---|
| Firebase database (399 reads, 3 writes, 12.2 MB) | 16.1 s | 55% | 19.9 s |
| X oEmbed requests (7 calls) | 5.2 s | 18% | 12.0 s |
| Chain service (refused, as in the log) | 2.0 s | 7% | 2.1 s |
| Dataset reload (CSV + cleaning) | 2.0 s | 7% | 16.0 s for reload of dataset, tokenizer and model together |
| Tokenizer refit | 1.7 s | 6% | (included above) |
| Model file reload (.h5) | 0.03 s | 0% | (included above) |
| Model prediction | 0.4 s | 2% | 2.3 s |
| Other Python (logging, parsing) | 0.8 s | 3% | |
| **Server time** | **29.2 s** | | **52.6 s** |

- Model prediction is 2% of a cold check. QTrust's latency comes from how it reads data, not from the model.
- The database time comes from whole-table reads: 399 reads for 191 stored tweets (382 in the log).
- The reload steps total 3.7 s here against 16.0 s in the log. The log estimated that figure from gaps between console timestamps in a single first run; this harness times each function directly. Differences in the oEmbed and prediction times are within what one run on a different day can show.

### Cold check against stored tweets (T3)

| Stored tweets | n | Median | Database reads | Database MB |
|---|---|---|---|---|
| 10 | 4 | 23.4 s | 37 | 0.2 |
| 100 | 4 | 25.1 s | 217 | 4.0 |
| 191 | 4 | 27.9 s | 399 | 12.2 |
| 300 | 4 | 40.2 s | 617 | 28.2 |
| 400 | 4 | 55.8 s | 817 | 48.1 |

Reads grow linearly (about two per stored tweet) and data downloaded grows roughly with the square of the table size, because each read fetches the whole table. Going from 191 to 400 tweets doubles the cold-check time. The 100-tweet point varied most (20.7–32.1 s). About 23 s does not depend on table size: scraping, dataset and tokenizer reloads and the refused chain call.

### Back-end start-up (T4)

| n | Median to ready | Import QTrust | Load model | Peak memory |
|---|---|---|---|---|
| 6 | 8.5 s | 7.5 s | 0.2 s | 621 MB |

Start-up is almost all TensorFlow and PennyLane imports.

### Accuracy on QTrust's random split (A1, A3)

26,839 test rows (`test_size=0.2`, `random_state=42`). The rebuild matches QTrust: same rows, same split, and a vocabulary equal to the saved `tokenizer.json`.

| Model | Accuracy | F1 | AUC-ROC | Brier | ECE (10 bins) | Accuracy on Disagree rows (n = 1,120) |
|---|---|---|---|---|---|---|
| **4i4o (served by the extension)** | **0.9839** | 0.9844 | 0.9974 | 0.0130 | 0.0070 | 0.9821 |
| 4i1o | 0.9839 | 0.9844 | 0.9977 | 0.0137 | 0.0348 | 0.9812 |
| 8i1o | 0.9840 | 0.9844 | 0.9971 | 0.0138 | 0.0280 | 0.9768 |
| 8i8o | 0.9824 | 0.9828 | 0.9977 | 0.0140 | 0.0090 | 0.9759 |

- The reported 98.28% is reproduced: all four models score 98.2–98.4%.
- **Every test row's claim also appears in training** (100% overlap; 1,058 claims among the rows QTrust keeps). This split measures recognition of known claims, not judgement of new ones, which is why A2 retrains on a claim-grouped split.
- Accuracy stays above 97.5% on tweets that disagree with their claim, so the models do not simply copy the claim's label; this is still measured on known claims.

## Observations

- **L20.** With an empty tweet table QTrust's first check fails with HTTP 500, because `generate_new_tweet_db_key` returns nothing when no tweet is stored yet. The sweep therefore starts at 10 tweets.
- **L21.** QTrust's random split puts every test claim in training as well (see A1), so the reported accuracy does not show performance on new claims.
