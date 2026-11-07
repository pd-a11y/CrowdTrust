# backend/ — Hosted scoring API, protected voting, score history (F8, F10, F11)

FastAPI, serving the public paths of `docs/api/openapi.yaml`. The contract comes first: a test fails if a route is added, removed or renamed without the spec, and every response in the tests is validated against its schema.

## What runs

- Public API: checks, posts, history, votes, account and needs votes. Data is kept in memory; `store.MemoryStore` defines the methods a persistent store implements.
- Every vote and account call verifies a Firebase ID token (FR-VT-1, NFR-SC-1). No key file: only `FIREBASE_PROJECT_ID` is needed.
- The crowd's numbers are hidden on the server until the user votes or voting closes (FR-VT-5).
- One vote per post, a weight cap for new accounts and rate limits (FR-VT-2, -3, -4). The limits are per instance.
- Votes are blended into the Trust Index with `crowd.blend` (F6).
- Was this explanation helpful? and Report a problem (FR-CL-7, FR-CL-8) are counted and kept per post, with no account or IP address (NFR-PR-1); neither touches a score.
- Degradation is expressed in the API (v1.3, system design 4.2.3): `fact_check.searched`, `reasons_status` and the `unavailable` reason of `post_unreadable`. The stubs never degrade; the failure handling itself comes with the robustness skeleton.

The other steps of a check are stubs in `pipeline.py`, each replaced by passing a class to `Pipeline(...)` in `main.create_app`:

| Step | Stub behaviour |
|---|---|
| Reading X posts (F3) | Every link is unreadable, so the extension's `page_text` is used |
| Relevance gate and fact-check lookup (F4) | Every post passes; no fact-check is found |
| Machine score (F5) | M = 50 for every post |

The internal routes (`/internal/*`) are in the contract but not implemented here.

## Run it

Python 3.12. From the repository root:

```bash
python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
```

```bash
pytest backend
```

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
| `main.py` | Routes, errors as the `Error` schema (400 for malformed requests), CORS, token checks |
| `service.py` | What each endpoint does, without HTTP |
| `models.py` | One class per schema in `openapi.yaml` |
| `pipeline.py` | The steps of a new check and their stubs |
| `store.py` | Stored posts, votes, users and checks |
| `auth.py` | Firebase ID token check and account deletion |
| `ids.py` | Post IDs: `x:<status id>` and `text:<SHA-256>` |
| `ratelimit.py` | 30 checks, 30 helpful answers and 10 reports a minute per IP; 10 votes a minute and 100 a day per account |
| `settings.py` | Values read from the environment, and the constants below |

## Constants

- New-account cap: a vote weighs at most 0.2 for the first 7 days.
- Fact-checks are looked up daily for 30 days after a post's first check.
- History: changes from votes are one entry per post per day (FR-HS-2).
