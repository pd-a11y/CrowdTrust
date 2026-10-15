# ml/ — Machine score (F5, F9)

Owner: Machine Score Lead. Milestones 004 and 008.

The calibrated machine score M combines a source score S with the content score C. C comes from QTrust's hybrid quantum model, retrained on claim-grouped data. SHAP explains each score.

Layout (create the folders as they are needed):

- `scripts/` — dataset download and split scripts
- `splits/` — split ID lists, committed; never the raw text
- `eval/` — evaluation scripts (accuracy, F1, AUC-ROC, Brier score, reliability diagram), shared with the QTrust baseline
- `data/` and `artifacts/` — local datasets and model weights, ignored by Git

Evaluation data: LIAR, TruthSeeker and PHEME, split so that no claim or event is shared between training and test data.
