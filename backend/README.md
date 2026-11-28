# backend/ — Hosted scoring API, protected voting, score history (F8, F10, F11)

FastAPI, serving the paths of `docs/api/openapi.yaml`. The contract comes first: a test fails if a route is added, removed or renamed without the spec, and every response in the tests is validated against its schema.

This is the skeleton of milestone 007 in the system design (chapter 4): the service's communication and degradation are complete before the real modules arrive, so the system can be measured on its own. Data lives in Firestore (4.1.4), or in memory for development and tests. The audit trail (4.1.8) is in place: every entry is hashed and chained, each day is anchored with a Merkle root, and the chain jobs run against a chain seam, with `ethereum.py` and the `CrowdTrustAudit` contract (`chain/`, `docs/chain/`) behind it. The service ships as a container (`Dockerfile`) that CD deploys to Cloud Run on every merge to main, with the database's rules and indexes, the website and the extension package (4.1.9, `docs/setup/deployment.md`); the three scheduler jobs are created once by `infra/04-scheduler.sh`.

## What runs

- Public API: checks, posts, history, votes, feedback, account and needs votes. `store.py` defines the store's interface; `MemoryStore` (development, tests) and `firestore_store.FirestoreStore` (hosted) implement it, and the same tests run on both.
- Every history entry has a canonical form and a hash chained to the previous one (4.1.8, table 4.7). `GET /posts/{id}/history` returns the fields to recompute them and the post's pseudonym `post_key`; `GET /audit/{day}` returns the leaves a day added to the Merkle log and the day's root (FR-HS-6, FR-HS-7).
- Every vote and account call verifies a Firebase ID token (FR-VT-1, NFR-SC-1). No key file: only `FIREBASE_PROJECT_ID` is needed. The three internal routes take only Cloud Scheduler's OIDC token (NFR-SC-5).
- The crowd's numbers are hidden on the server until the user votes or voting closes (FR-VT-5).
- One vote per post, a weight cap for new accounts and rate limits (FR-VT-2, -3, -4). The limits are per instance.
- Votes are blended into the Trust Index with `crowd.blend` (F6).
- Was this explanation helpful? and Report a problem (FR-CL-7, FR-CL-8) are counted and kept per post, with no account or IP address (NFR-PR-1); neither touches a score.
- `GET /healthz` is the startup probe and the uptime check; `MAINTENANCE_MODE=true` holds every public route at 503 with `Retry-After: 300` and lets the internal routes and the health check through (4.2.5).
- Every log line is a JSON object with a `severity` (`logs.py`), so Cloud Logging reads the request line's and the events' fields; `LOG_LEVEL` sets the service's level, libraries log from WARNING. No IP address, email or post text is logged (4.1.7).
- The address the rate limits count is the last entry of `X-Forwarded-For`, the one Cloud Run appends after whatever the caller sent; a forged prefix changes nothing (4.3.3).

## Seams, budgets and degradation (4.2.3)

The steps of a check are protocols in `pipeline.py`, each with a stub that a module replaces by passing its class to `Pipeline(...)` in `main.create_app`. The service calls every step under a time budget from `settings.py`; a step that runs over it is treated as failed, and the check degrades as table 4.9 of the system design says. The degradation is expressed in the API (v1.3), never hidden.

| Step | Seam | Budget | When it fails | The client sees |
|---|---|---|---|---|
| Reading an X post (F3) | `Reader.read` | N = 2 s | With `page_text`: scored as pasted text. Without: 422 `post_unreadable`, `reason` `unavailable` (`private` and `deleted` are normal results) | "X didn't respond. Check again in a moment." |
| Relevance gate (F4) | `Gate.check` | 0.3 s | Counts as pass; the result is marked `overridden` | "Checked anyway." |
| Fact-check lookup (F4) | `FactChecks.lookup` | N = 2 s | `fact_check.searched` false, score stays blended, searched again at `next_recheck_at` | "Fact-checks not searched yet. Trying again tomorrow." |
| Machine score and its reasons (F5) | `MachineScorer.score` | N = 2 s | The check fails: 503 `service_unavailable` with `retry_after` (a score cannot be missing). The reasons come with the score, so they never fail on their own: `reasons_status` is always `ready` | "CrowdTrust is busy right now." |
| Sepolia and the RPC provider (UC-10) | `Chain` | 10 s a call | Never on the waiting path: a batch that fails leaves its entries pending for the next run; a transaction not mined within 30 minutes is replaced with the same nonce and a higher fee | History entry "Pending" |
| The store | `Store` | — | Never degrades: when Firestore does not answer, or a transaction was aborted five times, `StoreUnavailable` becomes 503 with `Retry-After: 1` | "CrowdTrust is busy right now." |

The lookup and the model run side by side, so step 5 takes the longer of the two. Anything else a route throws becomes 503, never 500 (FR-HS-9). Each degradation is one JSON log line and a counter in `metrics.py` (`degraded_check`, `check_failed`, `external_failure`, …), with nothing personal in it. No work is left for after a response, so the service needs CPU only while it handles a request (request-based billing, 4.2.3).

### The machine score (4.1.5, B.9 to B.12)

- `MachineScorer.score(post, author)` returns a `MachineResult`: `m`, `c` and `s` (0 to 100, unrounded), `website_rating`, `author` (the record it was given, handed back as is), `items` (the reasons behind M, each a `ReasonItem`: factor, effect in points, label) and `text_sha256`, the SHA-256 of `post.text` as it was passed in. Plain data in and out, no database or network access, an exception on failure.
- The service reads the author's stored record by key and passes it in the contract's shape, `pipeline.AuthorRecord` (B.10): `handle`, `reputation` from `crowd.reputation` (0 to 1), `true_count` and `false_count`. Pasted text and page text get `None`; an author without a record gets the prior (0.5, zero counts); a removed author (UC-12) gets `reputation` null and zero counts, and the module scores that post as it scores pasted text, with `s` null and a source item of 0. The post keeps the record the service built as `machine.author`, never the module's copy.
- The reasons are the exact Shapley values of the score's factors, computed in the same step, so a scored post always has them. They add up to M − 50 before rounding. Their factors are the ones the contract (v1.4) can carry from the machine, `source` and `content`, one item each at most; the website (B.9) and the separate item of B.10 wait for the contract to name them.
- Rounding is the service's (B.9), half up, never Python's `round`: M and the blended index once each; the crowd's item is the difference of the two integers; the machine's items share round(M) − 50, each rounded down and the missing points going to the largest fractional parts, equal ones in the order source, content. The post keeps M unrounded (`m_unrounded`), so later votes blend from it.
- A result that breaks the interface fails the check as a model error does, and nothing is stored, so no post is kept that the API could not return: a `text_sha256` that is not the post text's (objective O3), a factor other than source and content, a factor twice, more items than factors, or items that cannot share round(M) − 50.
- `text_sha256` stays with the post (`posts.text_sha256`, never in the API), so that a word-level explanation can be matched to the text that was scored (4.1.5).
- `explain_words(text, before_batch=None)` sits beside `score` on `MachineScorer` and returns a `WordExplanation`: at most 10 words, 5 per direction (`real` or `fake`), weights from 0 to 1, the model version and the text's SHA-256, which equals the score's. Word details are an optional feature beyond the requirements (4.1.5, B.11): a module that offers none raises `NotImplementedError`, which the route, once it exists, answers with status `unavailable`, writing nothing; any other exception is a failure, answered with 503 and `retry_after` (B.6). It runs at most 500 model evaluations, in batches of 100, and calls `before_batch` before each batch; the callback may block while a waiting check runs first, or raise once T = 15 s has passed, which stops the explanation. Not built yet: the route `GET /posts/{post_id}/explanation` (B.6) and the inference semaphore that passes `before_batch` (4.2.4, B.12), so nothing calls `explain_words`.

## Concurrency and leases (4.2.2)

- Every transaction is a function that reads first and writes last, so the store can run it again: Firestore aborts a commit when another transaction changed what it read, and `FirestoreStore` tries five times at most, with a growing pause between attempts (0.2 to 1.6 s, ±50 %), then raises `StoreUnavailable`. One vote per account per post (I2) and one record per post are properties of the document keys.
- One running check per post (I3): `POST /checks` reads the post and its registration in one transaction. A second request for the same post while the first runs gets 202 with `Location` and polls `GET /checks/{id}`, which carries the stage; one that arrives after the check finished gets the result `from_cache`. The registration lives in the store (`checks/running__check:<post_id>`) with a 60 s lease; after it the check counts as interrupted (the instance was recycled) and the next request takes over.
- Under 50 simultaneous votes on one post, the count of votes equals the number of successful responses and the score equals a sequential run over the same votes (I1). On the emulator, which gives a retried transaction no place in line, only a few of the 50 land (2 to 13 in repeated runs) and the rest get 503 with `retry_after` 1; production Firestore queues contenders on document locks, and the capacity per post is measured as 4.3.4 says before it is relied on.
- Idempotent replays: a check for a post with a result returns it with `from_cache`; a second vote by the same account is 409 `already_voted`.
- One run per scheduled job (`checks/running__job:<name>`), under a lease the length of the scheduler's attempt deadline (15 min); a second trigger meanwhile is 409 `already_running`.
- Internal routes: `POST /internal/recheck` searches again for fact-checks on posts without a verdict (not searched, or due), 200 posts a run, and stops after five failures in a row; a verdict that applies sets the Trust Index through the rating table, closes voting, and updates the reputation of the voters who voted before it was published and the author's record (`crowd.reputation`; FR-CR-4, FR-CR-5). `POST /internal/chain/batch` (about every 15 minutes) settles earlier batches, then sends the pending first scores and verdicts as `ScoreRecorded` records, 100 a transaction. `POST /internal/chain/daily?day=` (00:10 Asia/Kuala_Lumpur, yesterday by default) closes the day's vote entries, anchors the Merkle log of every closed entry (`day_anchors`), sends the closed vote entries and one `DayRecorded` record. A transaction is signed and saved (`chain_batches`) before it is broadcast, so a run that stops in between sends the same bytes next time; a mined one is written back as `on_chain` with the block's time; one not mined within 30 minutes is replaced with the same nonce. Without `CHAIN_RPC_URL` nothing is sent and the entries stay pending.

The stubs: every link is unreadable (so the extension's `page_text` is used), every post passes the gate, no fact-check is found, M = 50 with one content reason of 0, and the word-level explanation finds no words.

## The audit trail (4.1.8)

- A history entry's canonical form is the twelve fields of table 4.7 (`v`, `post_key`, `seq`, `cause`, `before`, `after`, `machine`, `real_votes`, `fake_votes`, `at` as whole UTC seconds, `day`, `prev_hash`) as RFC 8785 JSON; `entry_hash` is its SHA-256. `prev_hash` is the previous entry's hash, 64 zeros for the first, so a post's entries form a chain. `post_key = HMAC-SHA256(AUDIT_HMAC_KEY, post_id ‖ k_post)`: without the post's `k_post`, or once the key is destroyed, no record can be tied to a post (NFR-PR-7).
- First scores and verdicts close as they are written. The day's votes accumulate on one open entry (FR-HS-2), which closes with its hash when the daily task runs or when a later entry supersedes it; a closed entry never changes (I4), and a vote that arrives while the task closes its entry is sent to a new entry by the store's conflict detection.
- The Merkle log (RFC 6962: leaves `SHA-256(0x00 ‖ entry_hash)`, nodes `SHA-256(0x01 ‖ left ‖ right)`, split at the largest power of two) holds every closed entry, ordered by closing day, then `(post_key, seq)`. A day's anchor keeps the roots of the log's perfect subtrees, so the next day's root is computed from that anchor and the new leaves alone (4.2.4); days the task missed are caught up by the next run.
- `verify.py` is the outsider's check in four steps (the history, each entry's event, the recomputed hash, the rebuilt log); `tests/test_chain.py` runs it against the fake chain on complete data and on tampered data. `tools/verify_audit.py` runs the same four steps against the API and any Sepolia node, with no key; `docs/chain/README.md` has the contract, the artifact, the measured gas and how to deploy.
- `audit.py` is pure functions of public standards, tested against RFC 6962's test vectors and as properties with Hypothesis: the incremental root equals the full rebuild for any split into days, and consecutive days satisfy the consistency proof.

## Run it

Python 3.12. From the repository root:

```bash
python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
```

```bash
pytest backend
```

The same tests run on the Firestore emulator, as CI does (Node 22 and Java 21 needed; `firebase.json` has the emulator's port and the paths of the rules and indexes):

```bash
CROWDTRUST_TEST_STORE=firestore npx --yes firebase-tools@14 emulators:exec --only firestore --project demo-crowdtrust "python -m pytest backend -q"
```

In PowerShell, set `$env:CROWDTRUST_TEST_STORE="firestore"` first.

`tests/test_robustness.py` is the failure matrix of table 4.9 as a test table, with the concurrency, lease and replay tests of 4.3.4: fake dependencies with a mode each (`ok`, `slow`, `hang`, `error`, `http_5xx`, `http_429`) and the budgets shrunk through `Settings`. `tests/test_audit.py` and `tests/test_chain.py` are the audit trail's unit and job tests, the latter with a fake chain whose modes are `ok`, `error`, `offline` and `drop`; `tests/test_ethereum.py` runs the real client, the jobs and the verification script against the compiled contract on an in-process chain (eth-tester); `tests/test_contract_source.py` (slow) recompiles the contract and compares it with the committed artifact.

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

### In a container

The image CD builds runs anywhere Docker does, in memory mode without any Google credentials:

```bash
docker build -t crowdtrust-api .
```

```bash
docker run --rm -p 8080:8080 -e CROWDTRUST_STORE=memory crowdtrust-api
```

`python tools/smoke.py --url http://localhost:8080` runs the four requests CD sends a new revision before it takes traffic. The weights of `ml/MODEL_MANIFEST.json`, when there is one, are downloaded into `ml/artifacts/` before the build and baked in; the container then reports their version in `/healthz` and in every score.

### Firestore

`CROWDTRUST_STORE=firestore` selects the hosted store; the project comes from `GOOGLE_CLOUD_PROJECT` and the credentials from the service account the instance runs as. The collections are those of system design 4.1.4 — `posts`, `votes`, `users`, `authors`, `history`, `checks`, `day_anchors` — plus `chain_batches`, the signed transactions the chain jobs settle, with deterministic keys (`votes/{post_id}__{uid}`, `history/{post_id}__{seq}`), the vote totals, the derived query fields (`needs_votes`, `recheck_active`, `recheck_due`) and the fields the API never returns (`k_post`, `text_sha256`, `m_unrounded`) on the post, and the registrations of running checks and jobs in `checks` under `running__<key>`. Three things are deployed with the database, from the repository root:

- the rules in `backend/firestore/firestore.rules`, which deny every client read and write (only the service reaches the database, NFR-SC-3): `firebase deploy --only firestore:rules`
- the composite indexes in `backend/firestore/firestore.indexes.json`, one per query: `firebase deploy --only firestore:indexes`
- the TTL policy on `expires_at` in `checks`, which removes finished checks after 7 days and registrations after their lease: `gcloud firestore fields ttls update expires_at --collection-group=checks --enable-ttl`

## Layout

| File | What it does |
|---|---|
| `main.py` | Routes, errors as the `Error` schema (400 for malformed requests, 503 for anything a module throws), maintenance mode, one JSON log line per request, CORS, token checks |
| `service.py` | What each endpoint does, without HTTP: budgets, degradation, leases, the rounding of the reasons (B.9), the scheduled jobs |
| `pipeline.py` | The seams of a check, the records they exchange, and their stubs |
| `budget.py` | Runs a step under its time cap |
| `metrics.py` | Counters and log lines for degraded checks and failed external calls |
| `scheduler.py` | Cloud Scheduler's OIDC token check |
| `logs.py` | JSON log lines with a severity, for Cloud Logging |
| `audit.py` | The canonical form and hash of an entry, the post's pseudonym, the RFC 6962 Merkle log and its consistency proofs |
| `chain.py` | The chain seam: `Record`, `Chain`, `NoChain`, `FakeChain` |
| `ethereum.py` | `EthereumChain`: the seam on web3.py against `CrowdTrustAudit` (EIP-1559, fee bumps, the ABI from `docs/chain/`); also reads the events for the outsider's check |
| `verify.py` | The outsider's four-step check, as functions of public data |
| `models.py` | One class per schema in `openapi.yaml` |
| `store.py` | The records and the store's interface (4.1.4), `MemoryStore`, `StoreUnavailable` |
| `firestore_store.py` | `FirestoreStore`: the same interface on Firestore, transactions with retries, the queries |
| `firestore/` | The rules (deny all) and the composite indexes, deployed with `firebase deploy` |
| `auth.py` | Firebase ID token check and account deletion |
| `ids.py` | Post IDs: `x:<status id>` and `text:<SHA-256>` |
| `ratelimit.py` | 30 checks, 30 helpful answers and 10 reports a minute per IP; 10 votes a minute and 100 a day per account |
| `settings.py` | Values read from the environment (in production from `config/prod.env`), and every number chapter 4 marks "待确认", in one place |

## Constants (`settings.py`)

In production each of these comes from `config/prod.env` as an environment variable (`RECHECK_DAYS`, `NEW_ACCOUNT_CAP`, `CROWD_K`, `EXTERNAL_TIMEOUT_S`, `CHAIN_BATCH_SIZE`, `RECHECK_BATCH`, `CHECK_LEASE_S`, `MODEL_VERSION`, `LOG_LEVEL`, …; the full list is `infra/config.py`); unset, the value below applies, and a value that is not a number stops the start, so a wrong file never becomes a revision that takes traffic.

- New-account cap: a vote weighs at most 0.2 for the first 7 days.
- Crowd weight: k = 40 in g(n) = n / (n + k), set by the crowd simulation (F12, `crowd/README.md`).
- Fact-checks are looked up daily for 30 days after a post's first check; the recheck job takes 200 posts a run.
- History: changes from votes are one entry per post per day (FR-HS-2).
- Budgets: N = 2 s for oEmbed, the fact-check lookup and the model, whose reasons come with it; 0.3 s for the gate. Leases: 60 s for a check, 15 min for a job. 503s ask for 1 s (store), 5 s (service) or 300 s (maintenance).
- Firestore (`firestore_store.py`): a transaction is attempted five times, with pauses of 0.2, 0.4, 0.8 and 1.6 s (±50 %) between attempts.
- Chain: 100 records a transaction; a transaction not mined within 30 minutes is replaced with the same nonce and fees a quarter higher per attempt; 10 s a call; a warning when the wallet holds less than 0.05 ETH (table 4.10). `AUDIT_HMAC_KEY`, `CHAIN_RPC_URL`, `CHAIN_CONTRACT_ADDRESS` and `CHAIN_PRIVATE_KEY` come from the environment (`.env.example`); the chain id is Sepolia's, 11155111. A set `CHAIN_RPC_URL` selects `EthereumChain`, otherwise `NoChain` sends nothing.
