# CrowdTrust

CrowdTrust gives a social media post a 0–100 Trust Index, with the main reasons behind it and a history of how the score changed. The score combines three kinds of evidence: a calibrated machine score, published fact-checks, and votes from signed-in users weighted by each voter's track record. It is a Taylor's University capstone project that builds on QTrust (Yap, 2026): the Chrome extension and website are rebuilt, the hybrid quantum content model is retrained, and one hosted API replaces the backend that QTrust ran on each user's machine.

The system is a test deployment, not a production release.

## Try it

The prototype runs at **<https://crowdtrust-1226.web.app>**, on a computer or a phone, with nothing to install.

### On the website

1. Paste the text of an English post and press **Check**, or press **Try this example**. The first check after a quiet time takes about 10 seconds, the next ones are faster.
2. The result shows the Trust Index (0 to 100), its band and the main reasons. **How this score was built** shows how the reasons add up; **Score history** shows every change.
3. Vote **Real** or **Fake**, one vote a post. Voting needs a sign-in: an email address and a password (open the link in the mail, then come back), or Google for the accounts the team has listed as test users. After your vote you see how the others voted.
4. **Account**, the icon at the top right, has your votes, **Sign out** and **Delete account**. Only you see there how each vote stands with a published fact-check, and how many of your votes matched one, which is what makes the weight of a vote grow.
5. **Report a problem** is on the result page, under **Check another post**. The report is kept 30 days for the team, which lists them with `tools/reports.py`; no mail is sent, and nobody answers it.

### In Chrome, on X

1. Open <https://crowdtrust-1226.web.app/extension.html> (**Get the Chrome extension**, at the foot of every page), download the zip and unzip it into a folder that stays where it is.
2. Open `chrome://extensions`, turn on **Developer mode**, press **Load unpacked** and choose that folder. Chrome 116 or newer.
3. Open a post on `x.com` and press the CrowdTrust icon, or right-click the post and choose **Check with CrowdTrust**. The side panel shows the same result as the website; its **Menu** has your account with your votes, How it works, Privacy and **Report a problem**.

### Check the record yourself

The score's changes are recorded on Ethereum Sepolia by the contract [`0x925751B684f7fF703119dC94D845B8E4E6374E37`](https://sepolia.etherscan.io/address/0x925751B684f7fF703119dC94D845B8E4E6374E37): a first check within about 15 minutes, a day's votes after midnight in Malaysia. Until then **Score history** says Pending; after it, **View record** opens the transaction on a block explorer, which anyone can read.

To compare a post's whole history with the chain, with no key and no access to the database, run this in the repository's folder, with the environment of **Getting started** active (`docs/chain/README.md` explains the steps):

```bash
python -m pip install -r backend/requirements.txt
python tools/verify_audit.py --api https://crowdtrust-api-157515625142.asia-southeast1.run.app --rpc https://sepolia.gateway.tenderly.co --contract 0x925751B684f7fF703119dC94D845B8E4E6374E37 --from-block 12249651 text:8ded1465c12100db2b83f79d4ba9920a67b0d6eedc6f6756aa5bc763de73fb1f
```

It reads the public API and a public Sepolia node, and checks the home page's example and yesterday's root. For another post, put its link, or the id in its result's address, in the place of the last word; `--day YYYY-MM-DD` takes another finished day.

### What is a stand-in today

| Part | Today |
|---|---|
| Machine score (`ml/`) | every post gets 50; the content model is not connected yet |
| Relevance gate (`factcheck/`) | every post goes on |
| Fact-checks (`factcheck/`) | searched with the Google Fact Check Tools API; the best match is shown as a related fact-check that doesn't change the score, and no verdict applies until the module's evaluation sample sets its threshold (system design 4.2.3.6) |
| Reading a link to X (`factcheck/`) | not connected: on the website, paste the post's text; the extension sends the text it sees on the page |
| Votes and the score they move, reputation, accounts, history, the record on Ethereum | work |

So today a post starts at 50 and moves with its votes, and no vote can be settled by a fact-check yet.

### On your computer, without any account

The website needs a backend to answer it. The mock is a pretend one on your own computer: sample posts in every state, a pretend sign-in, nothing saved, and no Google Cloud, Firebase or blockchain behind it. With Node.js 22, in the repository's folder:

```bash
cd web
npm ci
npm run mock   # the mock, on http://localhost:4010: leave it running
```

and in a second terminal:

```bash
cd web
npm run dev    # the website: open http://localhost:5173
```

For the extension against the same mock, `npm ci` and `npm run build:dev` in `extension/`, then **Load unpacked** on `extension/dist`. The real backend on your computer is in `backend/README.md`, and deploying your own in `docs/setup/README.md`.

Something does not work: `docs/troubleshooting.md` says where to look.

## How a check works

1. **Read the post.** A post checked before returns its stored result. Otherwise X links are read through the official API or oEmbed. If a link cannot be read, or the post comes from another platform, the user pastes the text. Pasted text has no author, so it gets no source score.
2. **Relevance gate.** Only English posts that make a checkable factual claim go on. Other posts show "No checkable claim", with a "Check anyway" option.
3. **Fact-check lookup.** Published fact-checks are searched with the Google Fact Check Tools API. A verdict applies only when the post supports the checked claim; a post that refutes the claim keeps its own score and shows the fact-check as related. In this build no verdict applies until the module's evaluation sample has set its threshold (system design 4.2.3.6), so every match is shown as related and changes no score. Posts without a verdict are rechecked daily for 30 days.
4. **Machine score M.** A source score (the author's reputation and the rating of the website of the organisation behind the author's account, from a table of organisation accounts; the post's links are not used) and a content score (the retrained QTrust model) are combined and calibrated, so that about 7 in 10 posts scored 70 turn out true.
5. **Crowd blend.** The dynamic entropy algorithm blends M with reputation-weighted votes into `blended_index`.
6. **Final score.** If a fact-check applies, `trust_index` follows its rating through a keyword table that maps each rating to 10, 25, 50, 75 or 90 (for example False 10, Mostly false 25, True 90) and `blended_index` is kept for reference. Otherwise `trust_index` equals `blended_index`.
7. **History and reputation.** Every score change is logged with its time, old and new values and cause, and recorded on Ethereum Sepolia in batches. When a fact-check's verdict applies (step 3), the Beta reputation engine updates the author's and the voters' reputation, counting only votes cast before the verdict.

```text
blended_index = (1 − w) · M + w · crowd
w             = g(n_eff) · (1 − e²),   g(n) = n / (n + k)
reputation    = (r + 1) / (r + s + 2)
```

`crowd` is the reputation-weighted share of Real votes (0–100), `e` its entropy, `n_eff` the reputation-weighted vote count and `k` a constant. Bands: Fake 0–29, Uncertain 30–69, Real 70–100.

## Rules the code must follow

- **Reasons add up.** The source, website (when the author's organisation is rated), content (SHAP) and crowd effects start from a baseline of 50 and sum to `blended_index`.
- **Hidden until you vote.** Before a user votes, the API returns only `crowd.weight_level` and, when low, `low_weight_reason`. `weight`, `real_share` and `n_eff` are returned only after the user votes or once voting has closed. Hiding them in the interface is not enough.
- **Protected voting.** One vote per post. The server checks the Firebase ID token, caps the weight of new accounts, and rate-limits by account and IP. Once a fact-check is published, new votes no longer change the score.
- **Personal data (PDPA).** Collect only what voting needs: email, account ID, votes, reputation, and IP addresses for rate limiting. IP addresses are deleted after 30 days. Deleting an account deletes its personal data and keeps its votes in anonymous form. Author reputation appears only in a post's explanation, never as a ranking, and is removed if the author asks. All personal data and author reputation are deleted when the project ends.
- **Post collection.** Read only public posts, and only when a user asks to check one. Never log in as the user or get around a login wall.
- **One contract.** `docs/api/openapi.yaml` is the source of truth for endpoints and field names.

## Repository layout

| Path | Contents | Features |
|---|---|---|
| `extension/` | Chrome extension (Manifest V3, side panel) | F1 |
| `web/` | Web version; reuses the side-panel components | F2, F14 |
| `shared/` | The UI package, result panel, API client, sign-in flow and mock API used by both front ends | |
| `backend/` | Hosted scoring API: runs a check across the modules, caching, protected voting, score history | F8, F10, F11 |
| `factcheck/` | Post retrieval, relevance gate, fact-check lookup | F3, F4 |
| `ml/` | Calibrated machine score, content model retraining, SHAP, offline evaluation | F5, F9, F12, F13 |
| `crowd/` | Beta reputation engine, dynamic entropy algorithm, crowd simulator | F6, F7, F12 |
| `chain/` | The `CrowdTrustAudit` contract (events only) with its compile and deploy scripts; the artifact is published in `docs/chain/` | F11 |
| `config/` | `prod.env`: the production environment's settings that are not secrets, the source of every deployment | |
| `infra/` | The once-only resources of the Google Cloud project (service accounts, secrets' containers, GitHub's identity, the scheduler's jobs), as scripts | |
| `docs/` | API contract, decision records, baseline report, setup guides | |
| `tests/` | Tests that span modules: end-to-end, contract, performance, security | |
| `tools/` | Scripts for outsiders and operators: `verify_audit.py` checks the audit trail from public data | F11 |
| `baseline/` | Cleaned, read-only snapshot of QTrust for baseline measurements | |

Unit tests live inside each module. `tests/` holds the tests that cross module boundaries. Each module's README says how to run it.

## Getting started

You need Git, Python 3.12 and Node.js 22 (LTS).

```bash
git clone https://github.com/pd-a11y/CrowdTrust.git
cd CrowdTrust
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
pre-commit install
```

`pre-commit install` adds checks that run on every commit: secret scanning, a 5 MB file limit, and Python lint and format. To run them on every file: `pre-commit run --all-files`.

Copy `.env.example` to `.env` and fill in the values you are given privately. Keep key files, such as a Firebase service-account JSON, outside the repository folder.

## Contributing

- **Secrets** live only in environment variables (a local `.env`, which Git ignores) or in GitHub Actions secrets. Never commit `.env` files, service-account JSON, private keys, API keys or tokens. If a secret is committed, even on a branch, rotate it first and tell the team: deleting the file does not remove it from Git history.
- **Data and models.** Raw datasets and model weights are not stored in Git; commit download scripts, split scripts and split ID lists (`ml/splits/`) instead. Files larger than 5 MB are rejected. No real user data (emails, votes, IP addresses, user-test answers) in code, test fixtures or logs.
- **Branches and pull requests.** `main` is protected: every change goes through a pull request with at least one approval and passing CI, and is squash-merged. Branch names are `<type>/<F-number>-<short-name>`, for example `feat/F8-vote-api`; commit messages follow Conventional Commits, for example `feat(backend): add vote endpoint`.
- **API changes** start in `docs/api/openapi.yaml`. Tell the leads whose modules use the changed endpoints.

## Credits

CrowdTrust builds on QTrust (Yap, 2026), a Taylor's University capstone project. `baseline/` keeps a cleaned copy of its code for baseline measurements.
