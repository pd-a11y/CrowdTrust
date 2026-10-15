# QTrust baseline

Milestone 001 (19 Oct – 1 Nov 2026): reproduce QTrust and record its scoring time and accuracy, as the reference that CrowdTrust is compared with.

The QTrust Baseline Reproduction Log (11 Oct 2026) showed QTrust running end to end and timed one new tweet at 52.6 s, of which 2.3 s was model prediction. This milestone turns that single run into repeatable measurements.

| Step | What | How | Status |
|---|---|---|---|
| T1 | Time per request: cold, warm and vote, 3 repeats per post | `tests/perf/run_all.ps1` | To do |
| T2 | Where a cold check spends its time | same run, `cold_breakdown.png` | To do |
| T3 | Cold-check time against stored tweets (10–400) | same run, `db_size_sweep.png` | To do |
| T4 | Back-end start-up time and memory | same run | To do |
| A1 | Accuracy on QTrust's own random split (reported: 98.28%) | `ml/eval/qtrust_accuracy.py` | To do |
| A2 | Accuracy on claims unseen in training (retrained on a claim-grouped split) | with the Machine Score Lead, after milestone 004 | To do |
| A3 | Accuracy on tweets that disagree with their claim | part of A1 | To do |

Timing runs on the reference machine of the reproduction log (Windows 11, 15.6 GB RAM) against a separate test Firebase project in QTrust's region, never the shared QTrust database. Results: `tests/perf/results/` and `ml/eval/results/`.

Observed while testing the harness (new, L20): with an empty tweet table QTrust's first check fails with HTTP 500, because `generate_new_tweet_db_key` returns nothing when no tweet is stored yet.
