# Handing over the machine score

For the Machine Score Lead (F5, F9): what the service expects of `ml/`, what a model release holds, how it is uploaded and shipped, and what the backend does with it. The rules are those of `MachineScorer` in `backend/pipeline/interfaces.py`, which wins where this page says less; the design is system design 4.1.5, 4.1.9 and appendix B.9 to B.12.

## 1. What you hand over

| What | Where |
|---|---|
| The scorer | `ml/scorer.py`, class `QTrustScorer`, beside an empty `ml/__init__.py` (as `crowd/` has) |
| Its tests | `ml/tests/`, with an `__init__.py`; CI runs them (`pyproject.toml` lists `ml` among the test paths) |
| The export step | your script in `ml/scripts/`, which writes the release's files |
| The release's files | the bucket that `MODEL_BUCKET` in `config/prod.env` names (`BUCKET` on this page, `gs://` included), in a folder named after the version |
| The manifest | `ml/MODEL_MANIFEST.json`: the version, the bucket, C0, and each file's path and SHA-256 |
| The golden samples | `tests/golden/samples.json`: twenty invented texts with the bands, reasons and time each may have (`tests/golden/README.md`) |
| The run-time packages | lines in `backend/requirements.txt`, each pinned to one version |
| The numbers | the served run's evaluation in `ml/eval/results/<version>/`, and the six figures of 4.1.9 measured with it |

Two pull requests kept the risk apart, and both are merged. The first had the scorer, its tests, the export step and the packages, and no manifest: the service kept the stand-in (`stub-0`) and production did not change. The second was the release, `qtrust-2026.12.1`: the manifest, the golden samples and the evaluation, once the files were in the bucket. Every merge to `main` deploys, so a later release, a new version, is again a pull request of its own, and its merge is what users see.

## 2. The class

```python
class QTrustScorer:
    def __init__(self, folder: Path, *, model_version: str, reference_content_score: float): ...
    def score(self, post: ReadPost, author: AuthorRecord | None) -> MachineResult: ...
    def explain_words(
        self, text: str, before_batch: Callable[[], None] | None = None
    ) -> WordExplanation: ...
```

The public service builds it once, while the app starts (`default_machine` in `backend/main.py`):

```python
QTrustScorer(Path("ml/artifacts") / version, model_version=version, reference_content_score=c0)
```

`folder` holds the files of that version as CD downloaded them; `model_version` is the manifest's `version`; `reference_content_score` is its C0. The records come from `backend.pipeline.interfaces`; the class needs nothing else of the backend.

- **Load everything in `__init__`**: weights, tokenizer, calibration. Raise when a file is missing or does not fit: the instance then does not start, and CD's golden-sample step stops the release before anything is deployed. Uvicorn takes no request until the app is built, so the startup probe passes only once the model is loaded (4.1.9).
- **Warm it up**: end `__init__` with one prediction, so that the first check does not pay for TensorFlow's first call.
- **Nothing from the network, nothing written**: no `nltk.download`, no cache folder, no file outside `folder`.
- **Import TensorFlow in `ml/scorer.py` or below it, never in `ml/__init__.py`**: the service imports `ml.scorer` only when it loads a model, so the tests and a laptop without TensorFlow keep working.
- Only the public service builds it. The internal service loads no content model, only the fact-check side's stance model (4.1.9); an image built without a manifest runs the stand-in.
- **The table of organisation accounts** (B.1), from which the website rating comes, is not an argument of `score`: like the weights, it is handed to the class when the service is assembled (4.1.5.7), through the constructor, once `default_machine` has a table to give.

### `score`

| `author` | When | `s` | `website_rating` | Reasons |
|---|---|---|---|---|
| `None` | pasted text, and an X post read from its page text (FR-CL-5) | `None` | `None` | `content` alone, its effect M − 50 |
| reputation 0.5, counts 0 | an author without a record | a number | the table's rating, or `None` | `source` (its effect 0), `website` when there is a rating, and `content` |
| a reputation | an author with a record | a number | the table's rating, or `None` | `source`, `website` when there is a rating, and `content` |
| reputation `None`, counts 0 | a removed author (UC-12, NFR-PR-4) | `None` | `None` | `source` of 0, its label saying the record was removed at the author's request (state 09e); `content` |

- `post.text` is the text the service stores, 1 to 5,000 characters. Clean it and cut it to the model's sequence length inside the class; `text_sha256` is `text_hash(post.text)` of the text as it was passed in, before any of that (objective O3).
- `m`, `c` and `s` are 0 to 100, unrounded, as Python floats (`float(x)` for a NumPy value): the service rounds and splits M's rounding among the reasons (B.9). `author` comes back as it was given.
- `website_rating` (B.1) is the rating, 0 to 100 as a Python float, of the website of the organisation behind the author's account: look the author's handle up in the table of organisation accounts, which gives the organisation's domain and that website's rating. The links in the post are not used, since a t.co short link would need expanding (4.2.3). Which inputs make up a rating is yours to decide (table B-1). It is `None` for an author the table does not list, and always in the first and last rows. With a rating, the result has a `website` item, whose label, one English sentence, names the domain; without one, it has none. S, the source score, comes from the author's record and this rating together (3.6.1), so a rating moves S as well as M. The service keeps the rating as you give it, and the clients show a Website line only for a `website` item.
- **Source score design:** let `rho` be the author's Beta reputation and `n = true_count + false_count`. Set `confidence = n / (n + k)` with release parameter `k = 2`, then `S = 50 + confidence × (100 × rho − 50)`. This uses reputation and the amount of fact-checked history: a new author stays at 50, sparse evidence moves S cautiously, and stronger history lets reputation carry more weight. The ERD currently has no independent X account credibility or publisher-rating data, so the scorer does not fabricate it.
- The reasons are the exact Shapley values of the function that combines the factors, two, or three with the website rating, so the function is evaluated 4 or 8 times (4.1.5.4). An absent factor is at its reference: the author at the prior with no record, 0.5; the content at C0; the website as for an author the table does not list, without a rating (B.1). The reference input, every factor at its reference, therefore still gives exactly 50. They add up to M − 50 (within 0.0001 of a point), at most one per factor (4.1.5). For one text, C does not depend on the author, and the first, second and fourth rows give the same M when none of them has a website rating. Between two authors with the same website rating, a better verified record gives a higher S, and with it a higher M (FR-MS-2).
- Time: within N = 2 s (`EXTERNAL_TIMEOUT_S`), the wait for the place of inference included; past it the check ends with 503. The design's figure is 0.4 s a prediction (C.4), on a Cloud Run instance of 1 vCPU and 2 GiB, one inference at a time on an instance (4.2.4), called from a worker thread.
- An exception fails the check (503, and the client tries again). So does a result with another text's hash, a factor other than `source`, `website` and `content`, a factor twice, a `website` item without a website rating or a rating without its item, or a rating that is not a number from 0 to 100 (step 5b in `backend/pipeline/pipeline.py`).

### `explain_words` (optional)

Word details are beyond the requirements (4.1.5): until you offer them, raise `NotImplementedError`, which the service answers with `unavailable`. Ship `score` first. When you offer them (B.11, B.12):

- `text` is the stored text that was scored, any of them: return the `text_hash` of the whole text as it was passed in, and the `model_version` the class was built with.
- At most 10 words, at most 5 towards each of `real` and `fake`, each weight 0 to 1 and relative to the others (not points). Clean and tokenise as for scoring; what the model does not read is not explained, and a text the cleaning leaves empty gets an empty list, not an exception.
- At most 500 model evaluations, in batches of at most 100 (SHAP's Partition explainer, masking by word). Call `before_batch()` before each call of the model, the first included, however many calls the explainer makes, and let its exception out at once: it lets waiting checks run first and raises once T = 15 s has passed. If that cannot work with the explainer, tell the Extension and Backend Lead (B.12's fallback).
- Those checks run on the same instance between two batches, so `score` may be called while an explanation is under way: keep an explanation's state in the call, not on the instance.

## 3. The files of a release

- **The bucket**: `BUCKET`, private (4.1.4), in `us-central1`, a US region within Cloud Storage's free tier (C.1). A release is a folder named after its version (C.1), and its files are never replaced: a new model is a new version. Your roles on the bucket add and read files, not delete or overwrite them (Access to the bucket, below).
- **The version**: letters, digits, `.`, `_` and `-`, at most 63 characters, for example `qtrust-2026.12`. Every score's `model_version` and `GET /health` show it (UC-11).
- **Data, never code**: the weights as Keras weights (`model.save_weights("quantum_4i4o.weights.h5")`, the class building the same architecture in code and calling `load_weights`), the tokenizer as JSON (`tokenizer.to_json()`), and the other parameters (calibration, the combining function, sequence length, vocabulary size) as JSON. No pickle, joblib or whole saved model: a file that runs code when it is loaded is not a model file. The design counts on `config.json`, one `quantum_4i4o.weights.h5` and `tokenizer.json`, about 23 MB (4.1.4.10, C.4).
- **The manifest**, `ml/MODEL_MANIFEST.json`, read by CD (`.github/scripts/fetch_models.py`, which refuses one that breaks these rules):

```json
{
  "version": "qtrust-2026.12",
  "bucket": "BUCKET",
  "reference_content_score": 47.25,
  "files": [
    {"path": "qtrust-2026.12/quantum_4i4o.weights.h5", "sha256": "<64 hex digits>"},
    {"path": "qtrust-2026.12/tokenizer.json", "sha256": "<64 hex digits>"}
  ]
}
```

- **C0**, `reference_content_score`: the content score at which M is exactly 50 for an author without a record, computed once for each version and written into the manifest (B.10). The service hands it to the class. If no content score gives exactly 50, tell the Extension and Backend Lead before the release: the difference then becomes a reason of its own, which needs a change of the contract (B.10).

## 4. Which weights to serve

The ablation script (`ml/scripts/retrain_claim_grouped.py`) saves each run's test predictions and metrics and, for each run of the hybrid model, its weights, its fitted tokenizer and its parameters (`model.weights.h5`, `tokenizer.json` and `config.json` in `candidate_models/hybrid-seed-<seed>/` of its output folder). The export step, `ml/scripts/export_qtrust_release.py`, takes the hybrid run with the lowest validation loss and writes the release's files from it, with that run's evaluation.

- **Labels**: FR-MS-4 asks for the content model to be retrained "with stance-aware labels". The script starts from `target`, the claim's truth, the same for every tweet of a claim (`BinaryNumTarget` holds the same value on every row), and takes the opposite for a tweet that is `Disagree` in `3_label_majority_answer`: in QTrust's file (`Truth_Seeker_DS_With_TimeStamps.csv`, the rows with a timestamp), 5,726 of the 134,194 tweets (4.3%). The rule, which each run writes into its `config.json` (`label_rule`): label 1 means the tweet agrees with a true claim or disagrees with a false claim.
- **Split and tokenizer**: as in the ablation: the claim-grouped split, the validation set 10% of the training claims, the tokenizer fitted on the training tweets only.
- **The run**: train the hybrid model with the seeds 0, 1 and 2, and serve the run with the lowest loss on the validation set. Never choose by the test results. In the release's folder of `ml/eval/results/`, keep that run's seed, its epochs, its validation loss and its test metrics, which are the served weights' own.
- **Calibration** (FR-MS-3): fitted on the validation set, its parameters exported with the weights; the Brier score, the expected calibration error and the reliability diagram of the calibrated M on the test set.
- In the ablation, all nine runs had their lowest validation loss after the first epoch, so early stopping kept the first epoch's weights. So did the run served as `qtrust-2026.12.1`: the hybrid model with seed 2, its validation loss 0.634 after epoch 1, its temperature 1.842 fitted on the validation set; on the claim-grouped test set (26,839 tweets of 212 claims), accuracy 0.804, F1 0.802, AUC 0.874, Brier score 0.152 and expected calibration error 0.092, with the reliability diagram, in `ml/eval/results/qtrust-2026.12.1/`.

## 5. Packages and limits

- The image is `python:3.12-slim` on Linux, and installs `backend/requirements.txt` only. Add what inference needs there, each package pinned: `tensorflow-cpu` rather than a build with CUDA, PennyLane, and no more. QTrust's `quantum_circuit_4_inputs.py` imports `torch` and `matplotlib`, and its `preprocess.py` downloads NLTK data when it is imported: copy what inference needs into `ml/` instead. The image has no `baseline/`.
- CI's `dependencies` job runs `pip-audit` on that file: a package with a known vulnerability fails the pull request.
- After the merge, CD scans the image and stops the deployment on a HIGH or CRITICAL finding (appendix D.3). In a Python package only an update clears one: `.github/image-scan-accepted.toml` accepts findings in the base image's own packages alone. Every image has TensorFlow in it since the first of the two pull requests, so every CD run's scan covers it.
- The instance has 1 vCPU and 2 GiB, and the startup probe gives it two minutes (C.4). The design's figures (C.4): a cold start of 20 to 45 s on Cloud Run, about 400 MB of memory, 0.4 s a prediction. With the served model, measure them again with one thread, together with the image size (4.1.9's six figures).

## 6. Tests

`backend/tests/machine_contract.py` checks a scorer against the interface: the four kinds of author above, a text of 5,000 characters, texts the cleaning leaves empty, the word-level explanation of each, and a check through the service. It needs a scorer that runs, not good weights, so build one from a small folder made in the test: random weights, a tokenizer fitted on a few invented texts, and that folder's own C0, computed as for a release (with another C0 the reasons do not add up to M − 50). The website rules hold whichever accounts the scorer's table lists. A better record must give a higher S and M (FR-MS-2), which the checks compare only between two authors with the same website rating, so a table lists both of the invented authors compared, `KNOWN` (`sample_city_news`) and `DOUBTED` (`sample_rumours`), at one rating, and then their website items are checked too, or neither of them; with one alone, or the two at different ratings, that comparison is skipped. CI runs it without the bucket:

```python
from backend.tests.machine_contract import check_machine_scorer
from ml.scorer import QTrustScorer


def test_the_scorer_keeps_the_interface(tmp_path):
    folder, c0 = write_small_release(tmp_path)  # your helper: random weights, and their C0
    scorer = QTrustScorer(folder, model_version="test-0", reference_content_score=c0)
    assert check_machine_scorer(scorer, "test-0") == []
```

This test needs TensorFlow, which CI installs from `backend/requirements.txt`, so it is not marked `slow`: only a test that needs the real files is, and CI skips those. Run the tests with `MODEL_VERSION` unset: `backend/main.py` builds the app when it is imported, and with a version set it loads that model, or stops when the manifest is not that version's.

How well the served weights score is the golden samples' to check: CD runs them inside the image it has just built, before anything is deployed, and a real model does not ship without its twenty (`tests/golden/README.md`). They check pasted texts only, which is why the source factor is checked by the contract above.

## 7. Releasing a model

1. Try the release on your machine first. Put its files in `ml/artifacts/<version>/` (Git ignores that folder), write the manifest with each file's SHA-256 (`sha256sum FILE`, or `Get-FileHash FILE` in PowerShell), and run the golden samples with the version set, in Git Bash from the repository root:

   ```
   MODEL_VERSION=qtrust-2026.12 python tools/golden.py
   ```

2. Upload the same files into the version's folder, from a terminal signed in with `gcloud auth login`:

   ```
   gcloud storage cp quantum_4i4o.weights.h5 tokenizer.json BUCKET/qtrust-2026.12/
   ```

   Use `gcloud` rather than the Cloud console, which also asks for permissions on the project that your roles do not give.
3. Open the pull request of the release: the manifest, the golden samples and the evaluation. CI checks the manifest's rules, that its bucket is `MODEL_BUCKET`, and that the twenty samples are there; while the user test is frozen it refuses a change of the manifest (`FREEZE` in `config/prod.env`, 4.1.9). The hashes and the samples' results are checked after the merge, by CD alone.
4. After the merge, CD reads the manifest, downloads each file and stops on a hash that does not match, builds the image with the files in it, runs the golden samples in it, and deploys. The new revision's `GET /health` shows the version. A release that CD stops holds back every later deployment too, until a pull request sets the manifest right: hence the first step.
5. Going back is a revision away: traffic goes back to the previous revision (`docs/runbook.md`), and a pull request that sets the manifest back keeps the next merge from deploying the bad model again.

## 8. Access to the bucket

The project owner runs `infra/01-project.sh`, which creates the bucket from `MODEL_BUCKET` in `config/prod.env` and lets CD's deployer read it. Then, in their own terminal, the owner gives the Machine Score Lead's Google account two roles on this bucket only: adding files, and listing and reading them.

```
gcloud storage buckets add-iam-policy-binding BUCKET --member=user:ACCOUNT --role=roles/storage.objectCreator
gcloud storage buckets add-iam-policy-binding BUCKET --member=user:ACCOUNT --role=roles/storage.objectViewer
```

`ACCOUNT` is that Google account's address, typed by the owner and never written into the repository. The owner tells the Machine Score Lead once both are done; until then the upload is refused. Neither role deletes or overwrites a file. They come off at decommissioning, with the bucket (`docs/decommissioning.md`).
