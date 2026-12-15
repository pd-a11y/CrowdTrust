# Finding what is wrong

One page for the whole team. First find **where** it goes wrong, then look at that place only. An alert email has its own page: `docs/runbook.md`, section 1. The console links open the project selected at the top of the page.

## 1. Where is it?

| What you see | Where it goes wrong | Go to |
|---|---|---|
| Something looks wrong, or a click does nothing | the page: `shared/`, `web/`, `extension/` | part 2 |
| "CrowdTrust is busy right now.", or another message instead of a result | the service: `backend/` | part 3 |
| The score or a reason is wrong | the module that gave it | part 4 |
| Sign-in fails | the page first, then Firebase | part 2, then part 5 |
| A red cross on GitHub | the tests, or the deployment | part 6 |
| History stays "Pending", or a score is never checked again | a scheduled job | part 5 |

Not errors today: no fact-check is found, and a link to X cannot be read. Reading posts through oEmbed, the relevance gate and the fact-check lookup on the live check path are stretch goals (Section 1.5.2), and the service runs their stand-ins. A history entry says "Pending" until the batch that records it: within about 15 minutes for a first check, after midnight in Malaysia for a day's votes.

## 2. The page

1. Press **F12** in Chrome or Edge, open **Console**, and do it again. A red line names the file.
2. Open **Network**, choose **Fetch/XHR**, and do it again. A red row is a request that failed: its **Status** and, under **Response**, its `code` say what (part 3).
3. No red row and no red line: the page itself is wrong. Write down the device, the browser and the steps; Safari and Chrome behave differently.
4. An old page after a deployment: **Ctrl + Shift + R**.
5. Play it on your computer, without the real service: `npm run dev` and, in a second terminal, `npm run mock` in `web/`. The mock can play every error: open `http://localhost:4010/__mock/scenario?name=busy` (the names are in `shared/README.md`).

## 3. The service

What the `code` of an answer means:

| Code | Status | What it is |
|---|---|---|
| `service_unavailable` | 503 | a part did not answer in time: the model, the database, or the 15 seconds were over. Look for the line in the logs |
| `rate_limited` | 429 | too many requests; the limits are in `config/prod.env` |
| `post_unreadable` | 422 | the link could not be read: private, deleted, not supported, or X did not answer |
| `check_failed` | 422 | the model failed on this post three times; it is not tried again until the model changes |
| `unauthorized`, `email_not_verified`, `consent_required` | 401, 403 | sign in, verify the email, or agree to the notice |
| `already_voted`, `voting_closed` | 409 | one vote a post; none after a verdict |
| `invalid_request`, `not_found` | 400, 404 | the page asked for the wrong thing: a defect of the page |

To find the line of **one** request: in Network, click the request, **Headers**, and copy the first part of `x-cloud-trace-context` (up to the `/` or `;`). Then in [Logs Explorer](https://console.cloud.google.com/logs/query):

```text
resource.type="cloud_run_revision" jsonPayload.request_id="<what you copied>"
```

More searches:

| You want | Search |
|---|---|
| everything that failed | `resource.type="cloud_run_revision" jsonPayload.status>=500` |
| the checks of one post | `jsonPayload.post_id="<post id>"` (it is in the address of the result page) |
| an outside service that failed | `jsonPayload.event="external_failure"` (its `dependency` says which) |
| a check that went on without a part | `jsonPayload.event="degraded_check"` |
| a defect of ours | `jsonPayload.event="unhandled_error"` |

A line holds the path, the status, the milliseconds (`ms`) and, in `calls`, how long each outside service took. It never holds an address, an email or a post's text.

## 4. The layers: which folder to open

Each layer calls only the one below it; `backend/tests/test_layers.py` fails when one does not.

| Layer | Folder | Does |
|---|---|---|
| The routes | `backend/api` | reads the request, checks the sign-in and the limits, forms the answer |
| The rules | `backend/service` | a check, a vote, the score, an account |
| The steps | `backend/pipeline` | calls each module under a time limit; `interfaces.py` says what each gives back |
| Outside | `backend/adapters` | the database, the blockchain, the keys |

| Wrong | Open |
|---|---|
| The post's text, the language gate, a fact-check | `factcheck/` (steps `Reader`, `Gate`, `FactChecks`) |
| The machine score, a reason of it | `ml/` (step `MachineScorer`); `model_version` in the answer says which model |
| How votes count, reputation | `crowd/` |
| The final number, the reasons' points, rounding | `backend/service/scoring.py` |
| A vote, or who may vote | `backend/service/vote.py`, `posts.py` |
| The history, or what goes on the chain | `backend/pipeline/audit.py`, `chain_recorder.py`; `chain/` |
| What the page draws | `shared/src/panel`, `shared/src/ui`; the website's own in `web/src`, the extension's in `extension/src` |
| What the page sends, retries, errors | `shared/src/api` |
| Sign-in and voting on the page | `shared/src/auth` |

## 5. The other places

- **The service is down or slow after a merge:** [Cloud Run](https://console.cloud.google.com/run), the service, **Revisions** (what runs since when) and **Metrics**. Going back to the revision before is `docs/runbook.md`, section 3.
- **The first request after a quiet time takes about 10 seconds:** no instance was running; it is not an error.
- **A scheduled job:** [Cloud Scheduler](https://console.cloud.google.com/cloudscheduler), the last status; in the logs `jsonPayload.event="run_summary"` says what the run did.
- **Sign-in:** Firebase console, **Authentication**: is the account there, is its email verified, is the site in **Settings, Authorized domains**.

## 6. A red cross on GitHub

Open the **Details** of the red job. The last lines name the failing test; its name says what should hold.

| Job | It checks | The same on your computer |
|---|---|---|
| `python` | the backend, the tools, the deployment's scripts | `python -m pytest backend tests -q` and `python -m ruff check .` |
| `node` | both front ends, with their browser tests | in `web/` and in `extension/`: `npm run lint`, `npm run test`, `npm run build`, `npm run test:e2e` |
| `dependencies` | known vulnerabilities of packages | `npm audit --audit-level=high` |
| `image` | the container starts and answers | Docker, then `docs/setup/deployment.md` |
| `secrets`, `hygiene` | keys in the files, file sizes, line ends | `pre-commit run --all-files` |
| `CD` | the deployment, after a merge | the step it stopped at; what is live stays live until the smoke test has passed |

- **Cancelled** shows a red cross too: a newer merge took over. It is not a failure.
- **A test that fails now and then** is a defect of the test or of the code, never "just run it again": find what it raced with.

## 7. Telling the others

Say: what you did, what you expected, what you saw (a screenshot), the device and the browser, the time, and the `x-cloud-trace-context` if you have it. No password, no key, no one's email.

## 8. So that it stays fixed

1. Write a test that fails because of it.
2. Fix it, in the layer it belongs to.
3. See the test pass, and the whole suite.
4. Open a pull request. Merging it goes live by itself in about five minutes.
