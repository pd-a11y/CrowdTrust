# Quantum layer ablation on the claim-grouped TruthSeeker split

Test: 26839 rows, 212 claims. Written 2026-11-25.

| Variant | Runs | AUC-ROC | Accuracy | F1 | Brier | ECE | Minutes per run |
|---|---|---|---|---|---|---|---|
| hybrid | 3 | 0.9134 +/- 0.0035 | 0.8310 +/- 0.0074 | 0.8280 +/- 0.0139 | 0.1245 +/- 0.0072 | 0.0637 +/- 0.0238 | 4.1 |
| dense4 | 3 | 0.9019 +/- 0.0069 | 0.8240 +/- 0.0084 | 0.8214 +/- 0.0109 | 0.1439 +/- 0.0050 | 0.1096 +/- 0.0052 | 1.0 |
| none | 3 | 0.8999 +/- 0.0034 | 0.8176 +/- 0.0048 | 0.8157 +/- 0.0061 | 0.1409 +/- 0.0021 | 0.1004 +/- 0.0019 | 1.0 |

## Paired comparison

Seed-averaged predictions, 95% interval over 1000 resamples of the test claims.

| A minus B | AUC-ROC | Accuracy |
|---|---|---|
| hybrid minus none | [+0.0039, +0.0260] | [+0.0027, +0.0228] |
| hybrid minus dense4 | [+0.0010, +0.0219] | [-0.0115, +0.0138] |

Largest change of a quantum weight after training, by seed: seed 0: 0.0437, seed 1: 0.6824, seed 2: 0.5952
