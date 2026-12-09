# QTrust release evaluation

- Version: `qtrust-2026.12`
- Variant: hybrid
- Selected seed: 0
- Best epoch: 1
- Best validation loss: 0.655157
- Test: 26,839 rows, 212 claims
- Temperature: 2.005653 (fit on validation data)
- Reference content score C0: 51.793493 (mean calibrated validation score)

| Metric | Selected model on claim-grouped test set |
|---|---:|
| accuracy | 0.797384 |
| f1 | 0.795225 |
| auc_roc | 0.866900 |
| brier | 0.152984 |
| ece_10_bins | 0.084976 |

Reliability diagram: [reliability.svg](reliability.svg)
