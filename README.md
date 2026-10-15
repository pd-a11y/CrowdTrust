# CrowdTrust

CrowdTrust gives a social media post a 0–100 Trust Index, with the main reasons behind it and a history of how the score changed. The score combines three kinds of evidence: a calibrated machine score, published fact-checks, and votes from signed-in users weighted by each voter's track record. It is a two-semester capstone project at Taylor's University (2026–2027) and an enhanced version of QTrust (Yap, 2026).

The system is a test deployment, not a production release. Anyone with the link can use it during the project, but it is not promoted to the public or maintained after the project.

## What changes from QTrust

| | QTrust | CrowdTrust |
|---|---|---|
| Backend | Flask server run on each user's machine | One hosted scoring service; the model loads once and scores are cached |
| Access | Sign-in before any check | Checking needs no account; voting needs a verified sign-in |
| Crowd | Votes count only after 50 votes, each vote equal | Dynamic entropy algorithm with reputation-weighted votes |
| Source | Not scored; only the tweet text | Author reputation (Beta, updated from fact-check verdicts) and website rating |
| Audit | ProximaX blockchain | Score history in the database |
| New | | Relevance gate, fact-check lookup, calibration, explanations |

Kept from QTrust: the Chrome extension and website (both rebuilt), the hybrid quantum content model (TensorFlow and PennyLane, retrained), and Firebase Authentication and Realtime Database.

## How a check works

1. **Read the post.** A post checked before returns its stored result at once. Otherwise X links are read through the official API or oEmbed. If a link cannot be read, or the post comes from another platform, the user pastes the text. Pasted text has no author, so it gets no source score.
2. **Relevance gate.** Only English posts and news related that make a checkable factual claim go on. Other posts show "No checkable claim", with a "Check anyway" option.
3. **Fact-check lookup.** Published fact-checks are searched with the Google Fact Check Tools API. A verdict applies only when the post supports the checked claim; a post that refutes the claim keeps its own score and shows the fact-check as related. Posts with no match are rechecked daily for a set period.
4. **Machine score M.** A source score (the author's reputation and the linked website's rating) and a content score (the retrained QTrust model) are combined and calibrated, so that the number means what it says: about 7 in 10 posts scored 70 should turn out true.
5. **Crowd blend.** The dynamic entropy algorithm blends M with reputation-weighted votes into `blended_index`.
6. **Final score.** If a fact-check applies, `trust_index` follows its rating (the mapping from rating to score is still to be decided) and `blended_index` is kept for reference. Otherwise `trust_index` equals `blended_index`.
7. **History and reputation.** Every score change is logged with its time, old and new values and cause. When a fact-check is published, the Beta reputation engine updates the author's and the voters' reputation, counting only votes cast before the verdict.

```text
blended_index = (1 − w) · M + w · crowd
w             = g(n_eff) · (1 − e²),   g(n) = n / (n + k)
reputation    = (r + 1) / (r + s + 2)
```

`crowd` is the reputation-weighted share of Real votes (0–100), `e` its entropy, `n_eff` the reputation-weighted vote count, and `k` a constant set in the crowd simulator. With `g` jumping from 0 to 1 at 50 votes and every vote weighted equally, the formula reduces to QTrust's.

Bands: Fake 0–29, Uncertain 30–69, Real 70–100.

## Rules the code must follow

- **Reasons add up.** The source, content (SHAP) and crowd effects start from a baseline of 50 and sum to `blended_index`.
- **Hidden until you vote.** Before a user votes, the API returns only `crowd.weight_level` (low, medium or high) and, when low, `low_weight_reason`. `weight`, `real_share` and `n_eff` are returned only after the user votes or once voting has closed. Hiding them in the interface is not enough.
- **Protected voting.** One vote per post. The server checks the Firebase ID token, caps the weight of new accounts, and rate-limits by account and IP. Once a fact-check is published, new votes no longer change the score.
- **Personal data (PDPA).** Collect only what voting needs: email, account ID, votes, reputation, and IP addresses for rate limiting. IP addresses are deleted after 30 days. Deleting an account deletes its personal data and keeps its votes in anonymous form. Author reputation appears only in a post's explanation, never as a ranking, and is removed if the author asks. All personal data and author reputation are deleted when the project ends.
- **Post collection.** Read only public posts, and only when a user asks to check one. Never log in as the user or get around a login wall.
- **One contract.** `docs/api/openapi.yaml` is the source of truth for endpoints and field names.

## How we evaluate

- **Machine score:** LIAR, TruthSeeker and PHEME, split so that no claim or event appears in both training and test data. Report AUC-ROC, F1, Brier score and a reliability diagram against a content-only baseline, with the fact-check lookup and caches switched off.
- **Relevance gate:** precision and recall on the English tweets of CheckThat! 2022 Task 1B and a collected set of non-news texts.
- **Fact-check lookup:** matching accuracy and coverage, labelled by two annotators (Cohen's kappa).
- **Crowd algorithm:** in the simulator, compare QTrust's rule, a smooth threshold and the full algorithm on Trust Index error, the votes needed to reach the right band, and robustness to coordinated voting, building reputation before attacking, and mass new accounts.
- **System:** end-to-end tests (the history matches the calculations; the model receives the post's text), timing against QTrust's 50 seconds per tweet, security tests, and a user test after ethics approval (task success, explanation accuracy, SUS and TAM).

## Repository layout

| Path | Contents | Owner | Features |
|---|---|---|---|
| `extension/` | Chrome extension (Manifest V3, side panel) | Extension and Backend Lead | F1 |
| `web/` | Web version; reuses the side-panel components | Extension and Backend Lead | F2; F14 (optional, Crowd and Reputation Lead) |
| `backend/` | Hosted scoring API: runs a check across the modules, caching, protected voting, score history | Extension and Backend Lead | F8, F10, F11 |
| `factcheck/` | Post retrieval, relevance gate, fact-check lookup | Fact-Check Lead | F3, F4 |
| `ml/` | Calibrated machine score, content model retraining, SHAP, offline evaluation | Machine Score Lead | F5, F9, F12; F13 (optional) |
| `crowd/` | Beta reputation engine, dynamic entropy algorithm, crowd simulator | Crowd and Reputation Lead | F6, F7, F12 |
| `docs/` | API contract, decision records, baseline report | All | |
| `tests/` | Tests that span modules: end-to-end, contract, performance, security | Coordinator and Test Lead | |
| `baseline/` | Cleaned, read-only snapshot of QTrust for baseline measurements | Extension and Backend Lead | |

Unit tests live inside each module. `tests/` holds the tests that cross module boundaries.

## Getting started

You need Git, Python 3.12 and Node.js 22 (LTS). On Windows, run these in PowerShell:

```powershell
git clone https://github.com/kong-pd/CrowdTrust.git
cd CrowdTrust
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1          # macOS or Linux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
pre-commit install
```

`pre-commit install` adds checks that run on every commit: secret scanning, a 5 MB file limit, and Python lint and format. The first commit after installing takes a few minutes while the tools download. To run the checks on every file: `pre-commit run --all-files`.

Copy `.env.example` to `.env` and fill in the values you are given privately. Keep key files, such as a Firebase service-account JSON, outside the repository folder.

## Working rules

### Secrets

- Secrets live only in environment variables (a local `.env`, which Git ignores) or in GitHub Actions secrets.
- Never commit `.env` files, service-account JSON, private keys, API keys or tokens.
- If a secret is committed, even on a branch, tell the team at once. Rotate the secret first: deleting the file does not remove it from Git history.

### Data and models

- Raw datasets and model weights are not stored in Git. Commit download scripts, split scripts and split ID lists (`ml/splits/`) instead.
- Files larger than 5 MB are rejected.
- No real user data (emails, votes, IP addresses, user-test answers) in code, test fixtures or logs.

### Branches, commits and pull requests

- `main` is protected. Every change goes through a pull request with at least one approval and passing CI.
- Branch names: `<type>/<F-number>-<short-name>`, for example `feat/F8-vote-api`, `fix/F1-panel-crash`, `docs/api-v1`.
- Commit messages are in English and follow Conventional Commits, for example `feat(backend): add vote endpoint`.
- Pull requests are squash-merged. Delete the branch after merging.
- API changes start in `docs/api/openapi.yaml`. Tell the leads whose modules use the changed endpoints.

### Release tags

Annotated tags mark three versions: `v0.1.0-freeze` (feature freeze, 20 Dec 2026), `v0.2.0-capstone1` (Capstone 1 report, mid-January 2027) and `v0.3.0-usertest` (user test, February 2027).

## Credits

CrowdTrust builds on QTrust (Yap, 2026), a Taylor's University capstone project. `baseline/` keeps a cleaned copy of its code for baseline measurements.
