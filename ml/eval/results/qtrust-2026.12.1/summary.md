# QTrust release evaluation

- Version: `qtrust-2026.12.1`
- Variant: hybrid
- Selected seed: 2
- Best epoch: 1
- Best validation loss: 0.634022
- Test: 26,839 rows, 212 claims
- Temperature: 1.841872 (fit on validation data)
- Reference content score C0: 52.369071 (mean calibrated validation score)

| Metric | Selected model on claim-grouped test set |
|---|---:|
| accuracy | 0.803979 |
| f1 | 0.802448 |
| auc_roc | 0.873793 |
| brier | 0.152105 |
| ece_10_bins | 0.092322 |

Reliability diagram: [reliability.svg](reliability.svg)
