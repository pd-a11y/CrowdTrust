# ml/eval — offline evaluation

Scripts that score content models on fixed splits. They are shared by the QTrust baseline and the retrained CrowdTrust model, so both are measured the same way: accuracy, F1, AUC-ROC, Brier score and a reliability diagram.

## QTrust baseline, step A1: its own random split

`qtrust_accuracy.py` rebuilds QTrust's dataset, tokenizer and `train_test_split(test_size=0.2, random_state=42)` exactly as QTrust's code does, then scores the saved models on the test rows. It also reports how many test rows share a claim with the training rows, which explains why that split overstates performance on new claims.

Needs the model files and dataset in `baseline/qtrust/extension/` (see `tests/perf/README.md`, step 3) and QTrust's Python environment:

```powershell
E:\venvs\qtrust312\Scripts\python.exe -B ml\eval\qtrust_accuracy.py --limit 500   # quick check
E:\venvs\qtrust312\Scripts\python.exe -B ml\eval\qtrust_accuracy.py               # deployed model, all test rows
E:\venvs\qtrust312\Scripts\python.exe -B ml\eval\qtrust_accuracy.py --models all  # all four models
```

Results go to `ml/eval/results/qtrust-random-split-<date>/`; per-row predictions in `raw/` stay local. A full run also writes the split to `ml/splits/truthseeker-qtrust-random/` (CSV row numbers and checksums, never tweet text).

Step A2, the same model retrained on a claim-grouped split, uses the Machine Score Lead's split files from milestone 004.
