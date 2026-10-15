# QTrust accuracy on its own random test split

Run 2026-10-15T13:11:26+08:00. Test rows evaluated: 26,839 of 26,839.

| Model | Accuracy | F1 | AUC-ROC | Brier | ECE (10 bins) | Seconds |
|---|---|---|---|---|---|---|
| 4i4o | 0.9839 | 0.9844 | 0.9974 | 0.0130 | 0.0070 | 11 |
| 4i1o | 0.9839 | 0.9844 | 0.9977 | 0.0137 | 0.0348 | 6 |
| 8i1o | 0.9840 | 0.9844 | 0.9971 | 0.0138 | 0.0280 | 16 |
| 8i8o | 0.9824 | 0.9828 | 0.9977 | 0.0140 | 0.0090 | 17 |

The QTrust report gives 98.28% for its best configuration. The model served by the extension is 4i4o.

## Checks

- Rows rebuilt the same way as QTrust's own function: True
- Split rebuilt the same way as QTrust's train_test_split call: True
- Vocabulary equal to the saved tokenizer.json: True
- Test rows whose claim also appears in training: 100.0% (1058 claims in the dataset). A high share means this split measures recognition of known claims, not judgement of new ones.
- 4i4o: accuracy on the 1120 test rows whose tweet disagrees with its claim: 0.9821
- 4i1o: accuracy on the 1120 test rows whose tweet disagrees with its claim: 0.9812
- 8i1o: accuracy on the 1120 test rows whose tweet disagrees with its claim: 0.9768
- 8i8o: accuracy on the 1120 test rows whose tweet disagrees with its claim: 0.9759
