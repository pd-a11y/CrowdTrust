# QTrust baseline timing

Machine: Windows-11-10.0.26200-SP0, 12th Gen Intel(R) Core(TM) i5-12500H, 15.6 GB RAM. Python 3.12.10, TensorFlow 2.16.2, PennyLane 0.44.0. Database region: asia-southeast1. Run started 2026-10-15T12:24:31+08:00.

Posts: 6 of 6 readable through X's oEmbed endpoint.

## Time per request (main batch)

| Scenario | n | Median (s) | IQR (s) | p95 (s) |
|---|---|---|---|---|
| cold | 18 | 29.2 | 28.0–32.9 | 38.9 |
| warm | 18 | 6.2 | 6.1–6.4 | 8.5 |
| vote | 18 | 2.1 | 2.1–2.2 | 3.3 |

## Where a cold check spends its time

Median of 18 cold checks; server time 29.2 s.

| Part | Median (s) | Share of server time |
|---|---|---|
| X oEmbed requests | 5.2 | 18% |
| Firebase database | 16.1 | 55% |
| Model file reload (.h5) | 0.0 | 0% |
| Dataset reload (CSV + cleaning) | 2.0 | 7% |
| Tokenizer refit | 1.7 | 6% |
| Model prediction | 0.4 | 2% |
| Chain service (refused) | 2.0 | 7% |
| Other Python (logging, parsing) | 0.8 | 3% |

## Calls per request (main batch, medians)

| Scenario | oEmbed calls | Database reads | Database writes | Database MB |
|---|---|---|---|---|
| cold | 7 | 399 | 3 | 12.2 |
| warm | 5 | 9 | 0 | 0.3 |
| vote | 2 | 13 | 2 | 0.4 |

## Cold check against stored tweets

| Stored tweets | n | Median (s) | Database reads | Database MB |
|---|---|---|---|---|
| 10 | 4 | 23.4 | 37 | 0.2 |
| 100 | 4 | 25.1 | 217 | 4.0 |
| 191 | 4 | 27.9 | 399 | 12.2 |
| 300 | 4 | 40.2 | 617 | 28.2 |
| 400 | 4 | 55.8 | 817 | 48.1 |

## Backend start-up

| n | Median to ready (s) | Import QTrust (s) | Load model (s) | Peak memory (MB) |
|---|---|---|---|---|
| 6 | 8.5 | 7.5 | 0.2 | 621 |

Reference: the single run in the QTrust Baseline Reproduction Log (11 Oct 2026) took 52.6 s for a new tweet, of which 2.3 s was model prediction.
