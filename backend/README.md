# backend/ — Hosted scoring API, protected voting, score history (F8, F10, F11)

Owner: Extension and Backend Lead. Milestone 009 (2 Nov – 13 Dec 2026).

FastAPI (decision 0002, D1), serving the public paths of `docs/api/openapi.yaml` v1.1. The contract comes first: a test fails if a route is added, removed or renamed without the spec, and every response in the tests is validated against its schema.

## Status

| Part | State |
|---|---|
| Public API: checks, posts, history, votes, account, needs votes | Done; data kept in memory |
| Firebase ID token check on every vote and account call (FR-VT-1, NFR-SC-1) | Done; no key file, only `FIREBASE_PROJECT_ID` |
| Crowd numbers hidden until the user votes or voting closes (FR-VT-5) | Done, on the server |
| One vote per post, new-account cap, rate limits (FR-VT-2, -3, -4) | Done; limits are per instance |
| Blending votes into the Trust Index (F6) | Uses `crowd.blend` |
| Firestore (D5) | Next: same methods as `store.MemoryStore` |
| Reading X posts with oEmbed (F3, D3) | Stub: every link is unreadable, so the extension's `page_text` is used |
| Relevance gate and fact-check lookup (F4) | Stubs: every post passes, no fact-check found |
| Machine score (F5) | Stub: M = 50 for every post |
| Internal routes (`/internal/*`), Sepolia batches (D6) | Not started |
| Deployment to Cloud Run (D2) | Not started; needs the billing account |

The stubs are in `pipeline.py`. Each lead replaces one by passing their class to `Pipeline(...)` in `main.create_app`.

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
| `ratelimit.py` | 30 checks a minute per IP; 10 votes a minute and 100 a day per account |

## Open values

- New-account cap: a vote weighs at most 0.2 for the first 7 days (`settings.py`). The crowd simulator (F12) will tune it.
- History: changes from votes are one entry per post per day (FR-HS-2).
