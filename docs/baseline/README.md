# QTrust baseline

Milestone 001 (19 Oct – 1 Nov 2026): reproduce QTrust and record its scoring time and accuracy.

- **Timing.** Per-stage timings over repeated runs, measured with `tests/perf/` against a separate test Firebase project, never the shared QTrust database.
- **Accuracy.** QTrust's own random split, to reproduce the reported 98.28%, and a claim-grouped split with claims unseen in training. Both use the same metrics as objective O1.

The method, results and charts land in this folder.
