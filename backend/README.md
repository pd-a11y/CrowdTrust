# backend/ — Hosted scoring API, protected voting, score history (F8, F10, F11)

FastAPI, serving the paths of `docs/api/openapi.yaml`. The contract comes first: a test fails if a route is added, removed or renamed without the spec, and every response in the tests is validated against its schema.

This is the skeleton of milestone 007 in the system design (chapter 4): the service's communication and degradation are complete before the real modules arrive, so the system can be measured on its own. Data is kept in memory; Firestore, Sepolia and the scheduler's real work come with the next milestones.

## What runs

- Public API: checks, posts, history, votes, feedback, account and needs votes. `store.MemoryStore` defines the methods a persistent store implements.
- Every vote and account call verifies a Firebase ID token (FR-VT-1, NFR-SC-1). No key file: only `FIREBASE_PROJECT_ID` is needed. The three internal routes take only Cloud Scheduler's OIDC token (NFR-SC-5).
- The crowd's numbers are hidden on the server until the user votes or voting closes (FR-VT-5).
- One vote per post, a weight cap for new accounts and rate limits (FR-VT-2, -3, -4). The limits are per instance.
- Votes are blended into the Trust Index with `crowd.blend` (F6).
- Was this explanation helpful? and Report a problem (FR-CL-7, FR-CL-8) are counted and kept per post, with no account or IP address (NFR-PR-1); neither touches a score.
- `GET /healthz` is the startup probe and the uptime check; `MAINTENANCE_MODE=true` holds every public route at 503 with `Retry-After: 300` and lets the internal routes and the health check through (4.2.5).

## Seams, budgets and degradation (4.2.3)

The steps of a check are protocols in `pipeline.py`, each with a stub that a module replaces by passing its class to `Pipeline(...)` in `main.create_app`. The service calls every step under a time budget from `settings.py`; a step that runs over it is treated as failed, and the check degrades as table 4.9 of the system design says. The degradation is expressed in the API (v1.3), never hidden.

| Step | Seam | Budget | When it fails | The client sees |
|---|---|---|---|---|
| Reading an X post (F3) | `Reader.read` | N = 2 s | With `page_text`: scored as pasted text. Without: 422 `post_unreadable`, `reason` `unavailable` (`private` and `deleted` are normal results) | "X didn't respond. Check again in a moment." |
| Relevance gate (F4) | `Gate.check` | 0.3 s | Counts as pass; the result is marked `overridden` | "Checked anyway." |
| Fact-check lookup (F4) | `FactChecks.lookup` | N = 2 s | `fact_check.searched` false, score stays blended, searched again at `next_recheck_at` | "Fact-checks not searched yet. Trying again tomorrow." |
| Machine score (F5) | `MachineScorer.score` | N = 2 s | The check fails: 503 `service_unavailable` with `retry_after` (a score cannot be missing) | "CrowdTrust is busy right now." |
| Explanation, SHAP (F9) | `Explainer.explain` | 1.5 s in the request, 10 s in all | `reasons_status` `pending` and `reasons` null; the items fill in in the background, or become `unavailable` | "Still being worked out." then the rows, or "Not available for this check." |
| The store | `MemoryStore` | — | Never degrades: `StoreUnavailable` becomes 503 with `Retry-After: 1` | "CrowdTrust is busy right now." |

The lookup and the model run side by side, so step 5 takes the longer of the two. Anything else a route throws becomes 503, never 500 (FR-HS-9). Each degradation is one JSON log line and a counter in `metrics.py` (`degraded_check`, `reasons_pending`, `external_failure`, …), with nothing personal in it.

## Concurrency and leases (4.2.2)

- One running check per post (I3): a second `POST /checks` for the same post while the first runs gets 202 with `Location`; it polls `GET /checks/{id}`, which carries the stage. The registration has a 60 s lease; after it the check counts as interrupted (the instance was recycled) and the next request takes over.
- Idempotent replays: a check for a post with a result returns it with `from_cache`; a second vote by the same account is 409 `already_voted`.
- One run per scheduled job, under a lease the length of the scheduler's attempt deadline (15 min); a second trigger meanwhile is 409 `already_running`.
- Internal routes: `POST /internal/recheck` searches again for fact-checks on posts without a verdict (not searched, or due), 200 posts a run, and stops after five failures in a row; a verdict that applies sets the Trust Index through the rating table (the reputation update that follows is the crowd module's step, not wired yet). `POST /internal/chain/batch` and `/chain/daily` are stubs that count the entries waiting for the chain.

The stubs: every link is unreadable (so the extension's `page_text` is used), every post passes the gate, no fact-check is found, M = 50, one content reason of 0.

## Run it

Python 3.12. From the repository root:

```bash
python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
```

```bash
pytest backend
```

`tests/test_robustness.py` is the failure matrix of table 4.9 as a test table, with the concurrency, lease and replay tests of 4.3.4: fake dependencies with a mode each (`ok`, `slow`, `hang`, `error`, `http_5xx`, `http_429`) and the budgets shrunk through `Settings`.

With the website:

```bash
export FIREBASE_PROJECT_ID=your-project CROWDTRUST_ALLOWED_ORIGINS=http://localhost:5173
uvicorn backend.main:app --reload
```

In PowerShell, set the variables with `$env:FIREBASE_PROJECT_ID="your-project"; $env:CROWDTRUST_ALLOWED_ORIGINS="http://localhost:5173"`.

Then start the website against it, with `VITE_API_BASE_URL=http://localhost:8000` and `VITE_AUTH_MODE=firebase` in `.env` (`docs/setup/firebase.md`):

```bash
cd web
npx vite
```

Checking works without signing in. Voting needs a real Firebase account, because the backend verifies every ID token; the fake sign-in only works with the mock (`npm run mock`).

## Layout

| File | What it does |
|---|---|
| `main.py` | Routes, errors as the `Error` schema (400 for malformed requests, 503 for anything a module throws), maintenance mode, one JSON log line per request, CORS, token checks |
| `service.py` | What each endpoint does, without HTTP: budgets, degradation, leases, the scheduled jobs |
| `pipeline.py` | The seams of a check and their stubs |
| `budget.py` | Runs a step under its time cap |
| `metrics.py` | Counters and log lines for degraded checks and failed external calls |
| `scheduler.py` | Cloud Scheduler's OIDC token check |
| `models.py` | One class per schema in `openapi.yaml` |
| `store.py` | Stored posts, votes, users and checks; `StoreUnavailable` |
| `auth.py` | Firebase ID token check and account deletion |
| `ids.py` | Post IDs: `x:<status id>` and `text:<SHA-256>` |
| `ratelimit.py` | 30 checks, 30 helpful answers and 10 reports a minute per IP; 10 votes a minute and 100 a day per account |
| `settings.py` | Values read from the environment, and every number chapter 4 marks "待确认", in one place |

## Constants (`settings.py`)

- New-account cap: a vote weighs at most 0.2 for the first 7 days.
- Fact-checks are looked up daily for 30 days after a post's first check; the recheck job takes 200 posts a run.
- History: changes from votes are one entry per post per day (FR-HS-2).
- Budgets: N = 2 s for oEmbed, the fact-check lookup and the model; 0.3 s for the gate; 1.5 s for the explanation in the request and 10 s in all. Leases: 60 s for a check, 15 min for a job. 503s ask for 1 s (store), 5 s (service) or 300 s (maintenance).
