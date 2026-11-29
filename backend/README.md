# backend/ — Hosted scoring API, protected voting, score history (F8, F10, F11)

FastAPI, serving the paths of `docs/api/openapi.yaml`. The contract comes first: a test fails if a route is added, removed or renamed without the spec, and every response in the tests is validated against its schema.

This is the skeleton of milestone 007 in the system design (chapter 4): the service's communication and degradation are complete before the real modules arrive, so the system can be measured on its own. Data lives in Firestore (4.1.4), or in memory for development and tests. The audit trail (4.1.8) is in place: every entry is hashed and chained, each day is anchored with a Merkle root, and the chain jobs run against a chain seam, with `adapters/ethereum.py` and the `CrowdTrustAudit` contract (`chain/`, `docs/chain/`) behind it. The service ships as one container (`Dockerfile`) that CD deploys as two Cloud Run services on every merge to main, with the database's rules and indexes, the website and the extension package (4.1.9, `docs/setup/deployment.md`); the three scheduler jobs are created once by `infra/04-scheduler.sh`.

## What runs

- Two services from one image (figure 4.2, C.2), chosen by `SERVICE_ROLE`: `public` (`crowdtrust-api`) mounts the public routes, `internal` (`crowdtrust-jobs`) only the three routes Cloud Scheduler calls, and a path of the other side answers 404 `not_found` like any unknown path. `GET /health` is on both. Unset is `all`, one process with every route, which is what a laptop and the tests run; any other value stops the start. `main.create_app` builds only what the role needs: the Firebase verifier and the account deletion for the public routes, the scheduler's verifier for the internal ones.
- Keys (4.1.7, `adapters/keys.py`): the four values come from the environment variables Cloud Run fills from Secret Manager when a revision starts (4.1.9), and none appears in a repr. The public service is given the HMAC key and the fact-check key, the internal one all four, so the public service has no RPC URL and its chain is `NoChain`: it computes `post_key` and sends nothing. With `CROWDTRUST_STORE=firestore` and no `AUDIT_HMAC_KEY` the app does not start; with the memory store an empty key is the development key (`main.keys_for`, the one place that decides).
- Public API: checks, posts, history, votes, feedback and reports, the word-level explanation, account and needs votes. `adapters/store.py` defines the store's interface; `adapters/memory_store.MemoryStore` (development, tests) and `adapters/firestore_store.FirestoreStore` (hosted) implement it, and the same tests run on both.
- Every history entry has a canonical form and a hash chained to the previous one (4.1.8, table 4.7). `GET /posts/{id}/history` returns the fields to recompute them and the post's pseudonym `post_key`; `GET /audit/{day}` returns the leaves a day added to the Merkle log and the day's root (FR-HS-6, FR-HS-7).
- Every vote and account call verifies a Firebase ID token (FR-VT-1, NFR-SC-1). No key file: only `FIREBASE_PROJECT_ID` is needed. The three internal routes take only Cloud Scheduler's OIDC token (NFR-SC-5).
- The crowd's numbers are hidden on the server until the user votes or voting closes (FR-VT-5).
- One vote per post, a weight cap for new accounts and rate limits (FR-VT-2, -3, -4). The limits are counted in the store, so they hold across instances (4.1.7, C.2): one document per key in `rate_limits` (`checks__<ip>`, `votes__<uid>`, `reports__<ip>`, `feedback__<uid>`) with the counts of the current clock minute and the current Malaysian day, counted by `Store.hit` in one transaction (one read, one write) before the service is called. Checks and the word-level explanation share 30 a minute and D = 1,000 a day per IP; votes 10 a minute and 100 a day per account; reports 10 a minute and 100 a day per IP; feedback 10 a minute per signed-in account. A refusal is 429 `rate_limited` with `retry_after`, the seconds until the window ends, except D, which is 503 `service_unavailable` with `retry_after`; a refusal writes nothing. `api/rate_limiter.RateLimiter` keeps, in the instance's memory, the keys it saw refused until their window ends and answers them without reading the database.
- The account's record (`users/{uid}`) is made only by `POST /me/consent` (4.1.7): the client sends the version of the privacy notice (14b) the user agreed to before signing up, right after sign-in; it must be `PRIVACY_NOTICE_VERSION`, and the record keeps it with `consented_at`, the server's time of receipt. The same version again changes nothing; a new one replaces both. `GET /me` returns `privacy_notice_version` (null, with the rest from the token, before there is a record) and writes nothing. The vote transaction reads the record first: without one, or without a version, the vote is 403 `consent_required` and nothing is written, so the client shows the notice and sends the vote again.
- An account is new while no fact-check has settled one of its votes (`r = s = 0`), however long ago it registered (FR-VT-3, C.2); its vote then weighs at most `NEW_ACCOUNT_CAP` (0.2). The rule is the crowd module's: the vote asks `Crowd.vote_weight(r, s, cap)` and `GET /me`'s `is_new_account` is `Crowd.is_new(r, s)`; `pipeline/crowd_module.py` holds it over `crowd.reputation.reputation` until `crowd/` has a function of its own. There is no age setting.
- `DELETE /me` runs three steps (4.1.7, C.2), the database before the identity, so that after any failure the user can still sign in and delete again. (1) A tombstone replaces the account's record at `users/{uid}`, whether or not there was one: the document holds only `deleted_at` and `expires_at`, 24 hours later, on which the TTL of `users` removes it, and the email, the name, the picture and the reputation are gone. (2) `Accounts.release_votes(uid)` takes the account's votes, from `votes_of(uid)`, one transaction each (three reads: the vote by its key, the post, the post's latest entry): on a post whose voting has closed the vote is written again under a random key without the account and the original deleted, and the post's totals and history do not move (FR-HS-5); on a post still open its weight and count come out of the totals, the score is blended again and the change logged in the day's votes entry (accumulated on today's open one, appended otherwise), and the vote is deleted, so the same person signing up again is not counted twice; a vote whose post is gone is deleted. (3) The account is deleted at Firebase Authentication; one that no longer exists counts as deleted. A step that fails answers 503 `service_unavailable` with `retry_after` (the identity provider's failure is counted as `external_failure`, dependency `auth`), and the client sends the request again: it runs from the start, and a released vote no longer comes back from the query, so each vote is handled once. Voiding a group of accounts will run the same `release_votes`.
- Every request that reads the account's record reads it through `Accounts.account_of`, the first read of the consent's and the vote's transactions and the one read of `GET /me`: a tombstone is 401 `unauthorized`, so a token issued before the deletion is refused until it expires and no call makes the record again (FR-VT-6). `GET /me/votes` of that token lists nothing, since the votes are released. The vote also refuses a disabled account (`UserRecord.disabled_at`, table 4.3) with 401 `unauthorized`, before anything else and writing nothing (C.2). Nothing writes `disabled_at` yet: voiding a group of accounts, which sets it, is a later step. The settlement of a verdict reads the record directly and skips a tombstone, which has no reputation to change.
- Votes are blended into the Trust Index with `crowd.blend` (F6). A vote's weight and the reputation it was cast with are kept as whole thousandths (`half_up(1000 × weight)`, once, when the vote is cast), and the post's totals `real_weight` and `fake_weight` add them as integers, so the same votes give the same totals and the same score in any order (4.1.5); they are divided by 1000 only where `crowd.blend` is called.
- Was this explanation helpful? (FR-CL-7) is stored only while the study switch is on (`STUDY=true`, 4.1.6) and only for a test account whose ID token carries the custom claim `participant`: one document per post and participant number, `feedback/{post_id}__{participant}`, replaced by a later answer, never with a uid; every other answer is answered 204 and writes nothing. Report a problem (FR-CL-8) is one document per post and report, `reports/{post_id}__{digest}` (the SHA-256 of the option and the note): a repeat raises its `count`, and it expires 30 days after the first one (`expires_at`, TTL), with no uid or IP address (tables 4.3, 4.4). Neither touches a score.
- `GET /posts/{id}/explanation` (B.6) returns the post's saved word-level explanation, or works it out once through `Pipeline.explain` (one at a time per instance, within T = 15 s) and saves it on the post; `unavailable` when the post was scored by another model version or the model offers no word details; 503 with `retry_after` on a failure, and nothing is written.
- `GET /health` is the startup probe and the uptime check of both services, 503 until the model is loaded. `MAINTENANCE_MODE=true` holds every public and internal route at 503 with `Retry-After: 300`, so nothing is written; only `/health` and CORS preflights answer (4.2.5). `infra/maintenance.sh on|off` sets it on both services and pauses or resumes the three scheduler jobs with it (`docs/runbook.md`, section 2).
- Every log line is a JSON object with a `severity` (`logs.py`), so Cloud Logging reads the request line's and the events' fields; `LOG_LEVEL` sets the service's level, libraries log from WARNING. No IP address, email or post text is logged (4.1.7).
- The address the rate limits count is the last entry of `X-Forwarded-For`, the one Cloud Run appends after whatever the caller sent; a forged prefix changes nothing (4.3.3).

## Seams, budgets and degradation (4.2.3)

The steps of a check are protocols in `pipeline/interfaces.py`, each with a stub (`pipeline/stubs.py`) that a module replaces by passing its class to `Pipeline(...)` in `main.create_app`. The pipeline (`pipeline/pipeline.py`) calls every step under a time budget from `settings.py`; a step that runs over it is treated as failed, and the check degrades as table 4.9 of the system design says. The degradation is expressed in the API (v1.3), never hidden.

| Step | Seam | Budget | When it fails | The client sees |
|---|---|---|---|---|
| Reading an X post (F3) | `Reader.read` | N = 2 s | X did not answer (a timeout, an error, 5xx, 429): with `page_text`, the link's check closes failed and the page text is checked as pasted text under its own id, `text:<SHA-256>`, with `read_via` `page_text`; the answer is that check's, and the link's id gets no result. Without `page_text`: 422 `post_unreadable`, `reason` `unavailable`. `private` and `deleted` are normal results: 422 with that reason, and the page text is dropped | "X didn't respond. Check again in a moment." / "Couldn't read this post" |
| Relevance gate (F4) | `Gate.check` | 1.0 s (budget 0.3 s) | The check fails: 503 `service_unavailable` with `retry_after`, and nothing of a result is stored. Never a pass: `overridden` is true only when the user chose "Check anyway" | "CrowdTrust is busy right now." |
| Fact-check lookup (F4) | `FactChecks.lookup` | N = 2 s | `fact_check.searched` false, score stays blended, searched again at `next_recheck_at` | "Fact-checks not searched yet. Trying again tomorrow." |
| Machine score and its reasons (F5) | `MachineScorer.score` | N = 2 s, shared with the lookup | The check fails: 503 `service_unavailable` with `retry_after` (a score cannot be missing). The reasons come with the score, so they never fail on their own. Three such failures of a post in a row under one model version: 422 `check_failed` until the model version changes, with nothing registered or run (B.2) | "CrowdTrust is busy right now."; for `check_failed`, a note that retrying will not help |
| The whole request (4.2.1) | `POST /checks` | T = 15 s | 503 `service_unavailable` with `retry_after`; the check is not closed, and its registration stands until its lease ends, when the next request takes it over | "CrowdTrust is busy right now." |
| Sepolia and the RPC provider (UC-10) | `Chain` | 10 s a call | Never on the waiting path: a batch that fails leaves its entries pending for the next run; a transaction not mined within 30 minutes is replaced with the same nonce and a higher fee | History entry "Pending" |
| The store | `Store` | — | Never degrades: when Firestore does not answer, or a transaction was aborted five times, `StoreUnavailable` becomes 503 with `Retry-After: 1` | "CrowdTrust is busy right now." |

The lookup and the model run side by side under one limit of N seconds, taken once before both start, so step 5 takes the longer of the two, never N twice. T is taken once when the `POST /checks` route starts, before its rate limit is counted (`pipeline/budget.Deadline`): no wait on a step is longer than what is left of it, and it is checked before the registration, between the steps and before the close. Anything else a route throws becomes 503, never 500 (FR-HS-9). Each degradation is one JSON log line and a counter in `metrics.py` (`degraded_check`, `check_failed`, `external_failure`, …), with nothing personal in it. No work is left for after a response, so the service needs CPU only while it handles a request (request-based billing, 4.2.3).

### The machine score (4.1.5, B.9 to B.12)

- `MachineScorer.score(post, author)` returns a `MachineResult`: `m`, `c` and `s` (0 to 100, unrounded), `website_rating`, `author` (the record it was given, handed back as is), `items` (the reasons behind M, each a `ReasonItem`: factor, effect in points, label) and `text_sha256`, the SHA-256 of `post.text` as it was passed in. Plain data in and out, no database or network access, an exception on failure.
- The service reads the author's stored record by key and passes it in the contract's shape, `pipeline.AuthorRecord` (B.10): `handle`, `reputation` from `crowd.reputation` (0 to 1), `true_count` and `false_count`. Pasted text and page text get `None`; an author without a record gets the prior (0.5, zero counts); a removed author (UC-12) gets `reputation` null and zero counts, and the module scores that post as it scores pasted text, with `s` null and a source item of 0. The post keeps the record the service built as `machine.author`, never the module's copy.
- The reasons are the exact Shapley values of the score's factors, computed in the same step, so a scored post always has them. They add up to M − 50 before rounding. Their factors are the ones the contract (v1.5) can carry from the machine, `source` and `content`, one item each at most; the website (B.9) and the separate item of B.10 wait for the contract to name them.
- Rounding is the service's (B.9), half up, never Python's `round`: M and the blended index once each; the crowd's item is the difference of the two integers; the machine's items share round(M) − 50, each rounded down and the missing points going to the largest fractional parts, equal ones in the order source, content. The post keeps M unrounded (`m_unrounded`), so later votes blend from it.
- A result that breaks the interface fails the check as a model error does, and nothing is stored, so no post is kept that the API could not return: a `text_sha256` that is not the post text's (objective O3), a factor other than source and content, a factor twice, more items than factors, or items that cannot share round(M) − 50.
- `text_sha256` stays with the post (`posts.text_sha256`, never in the API), so that a word-level explanation can be matched to the text that was scored (4.1.5).
- `explain_words(text, before_batch=None)` sits beside `score` on `MachineScorer` and returns a `WordExplanation`: at most 10 words, 5 per direction (`real` or `fake`), weights from 0 to 1, the model version and the text's SHA-256, which equals the score's. Word details are an optional feature beyond the requirements (4.1.5, B.11): a module that offers none raises `NotImplementedError`, which the route answers with status `unavailable`, writing nothing; any other exception is a failure, answered with 503 and `retry_after` (B.6). It runs at most 500 model evaluations, in batches of 100, and calls `before_batch` before each batch; the callback may block while a waiting check runs first, or raise once T = 15 s has passed, which stops the explanation. The route `GET /posts/{post_id}/explanation` (B.6) calls it through `Pipeline.explain`, one explanation at a time on an instance.
- One inference at a time (4.2.4, B.12): `pipeline/inference.Inference`, shared by the prediction and the explanation. A prediction takes the place inside its worker thread and keeps it until the module returns, also after the wait for it gave up (a timeout limits the wait, not the work). The explanation takes it too, and its `before_batch` gives it up, lets every waiting prediction run, takes it again, and only then looks at T, so a check waits at most one batch. A plain semaphore cannot promise that order; the place is a flag under a condition with a count of the predictions waiting.

## Concurrency and leases (4.2.2)

- Every transaction is a function that reads first and writes last, so the store can run it again: Firestore aborts a commit when another transaction changed what it read, and `FirestoreStore` tries five times at most, with a growing pause between attempts (0.2 to 1.6 s, ±50 %), then raises `StoreUnavailable`. One vote per account per post (I2) and one record per post are properties of the document keys.
- One running check per post (I3), registered on the post (4.2.2, C.6): `posts/{id}.running_check_id` names `checks/{check_id}`, which holds the check's `status` (`running`, `done`, `failed`), `started_at` and, for a failed one, its `error`. `POST /checks` reads the post and the check it points to in one transaction: a stored result is the answer and nothing is written (`from_cache` true, a fresh `check_id` that names no stored check, so polling it is 404); a check running and started less than 60 s ago (the lease) is answered 202 with `Location`; otherwise a new check and the pointer are written, two writes, and the post's document is made if it had none. Until a check closes with a result, that document holds only the post's id, the pointer and the failure count, and no reader sees it: `GET /posts/{id}`, the history, the vote, the explanation, feedback and reports answer 404, and neither query selects it (`posts.holds_result`).
- The run writes nothing. The closing transaction reads the post first and writes only if it still points to this check: with a result, the post (pointer cleared, failure count 0), the first history entry and the check `done`, three writes; with an error the client is told (`post_unreadable`, the gate's or the model's 503), the pointer cleared (and, for the model, the failure count) and the check `failed` with the Error body, two writes. A check taken over after its lease finds another check on the post and writes nothing, so there is one `first_check` entry; it answers with the stored result, as from the store, or 503. A check that ran out of T or whose instance stopped writes nothing: its registration expires by the clock, and nobody writes that it expired.
- A poller reads the check document only. Running within its lease, its stage is worked out from `started_at` and the typical time of the steps before the last (reading, checking the claim, finding fact-checks; `Settings.stage_*`), never written (4.1.3), and the last step, scoring, lasts until the close; `typical_seconds` is the median of this instance's recent checks. Running past its lease, it reads `failed` with `service_unavailable` (derived). Done, the result is the post's, built for the caller. Failed, its error.
- Reads and writes, as `tests/test_check_life.py` counts them on a counting store: a stored result 1 read, no write; a new post 3 reads (the post, the author, the post again at the close; pasted text has no author) and 5 writes (2 at registration, 3 at the close); taking over an expired check adds the read of that check; the late close of a taken-over check 1 read, no write. Lines 277 and 1684 of the design count 4 reads and at most 7 writes: the read of the running check (here only when the post points to one), the fact-check cache's read and write (the module's, not yet built), and the author's record in the close (a later step).
- Under 50 simultaneous votes on one post, the count of votes equals the number of successful responses and the score equals a sequential run over the same votes (I1). On the emulator, which gives a retried transaction no place in line, only a few of the 50 land (2 to 13 in repeated runs) and the rest get 503 with `retry_after` 1; production Firestore queues contenders on document locks, and the capacity per post is measured as 4.3.4 says before it is relied on.
- Idempotent replays: a check for a post with a result returns it with `from_cache` and writes nothing; a second vote by the same account is 409 `already_voted`.
- One run per scheduled job (`checks/running__job:<name>`), under a lease the length of the scheduler's attempt deadline (15 min); a second trigger meanwhile is 409 `already_running`.
- Internal routes: `POST /internal/recheck` searches again for fact-checks on posts without a verdict (not searched, or due), 200 posts a run, and stops after five failures in a row; a verdict that applies sets the Trust Index through the rating table, closes voting, and updates the reputation of the voters who voted before it was published and the author's record (`crowd.reputation`; FR-CR-4, FR-CR-5). `POST /internal/chain/batch` (about every 15 minutes) settles earlier batches, then sends the pending first scores and verdicts as `ScoreRecorded` records, 100 a transaction. `POST /internal/chain/daily?day=` (00:10 Asia/Kuala_Lumpur, yesterday by default) closes the day's vote entries, anchors the Merkle log of every closed entry (`day_anchors`), sends the closed vote entries and one `DayRecorded` record. A transaction is signed and saved (`chain_batches`) before it is broadcast, so a run that stops in between sends the same bytes next time; a mined one is written back as `on_chain` with the block's time; one not mined within 30 minutes is replaced with the same nonce. Without `CHAIN_RPC_URL` nothing is sent and the entries stay pending.

The stubs: X never answers a link (`unavailable`, so the extension's `page_text` is checked under its own id), every post passes the gate, no fact-check is found, M = 50 with one content reason of 0, and the word-level explanation finds no words.

## The audit trail (4.1.8)

- A history entry's canonical form is the twelve fields of table 4.7 (`v`, `post_key`, `seq`, `cause`, `before`, `after`, `machine`, `real_votes`, `fake_votes`, `at` as whole UTC seconds, `day`, `prev_hash`) as RFC 8785 JSON; `entry_hash` is its SHA-256. `prev_hash` is the previous entry's hash, 64 zeros for the first, so a post's entries form a chain. `post_key = HMAC-SHA256(AUDIT_HMAC_KEY, post_id ‖ k_post)`: without the post's `k_post`, or once the key is destroyed, no record can be tied to a post (NFR-PR-7).
- First scores and verdicts close as they are written. The day's votes accumulate on one open entry (FR-HS-2), which closes with its hash when the daily task runs or when a later entry supersedes it; a closed entry never changes (I4), and a vote that arrives while the task closes its entry is sent to a new entry by the store's conflict detection. In the store an open entry's `chain_status` is `open`, so the chain jobs never read it; closing sets `pending`, and a mined batch `on_chain`. The API shows `open` as `pending` (C.1).
- History is append-only in the store: `append_history` creates an entry and fails (`EntryExists`, and the whole transaction with it) when its key is taken, so no entry is overwritten by a later one with the same number; `put_entry` changes an entry by its key, only for the three changes the design allows (the day's votes accumulating on the open entry, closing it, and its chain status).
- The Merkle log (RFC 6962: leaves `SHA-256(0x00 ‖ entry_hash)`, nodes `SHA-256(0x01 ‖ left ‖ right)`, split at the largest power of two) holds every closed entry, ordered by closing day, then `(post_key, seq)`. A day's anchor keeps the roots of the log's perfect subtrees, so the next day's root is computed from that anchor and the new leaves alone (4.2.4); days the task missed are caught up by the next run.
- `pipeline/verify.py` is the outsider's check in four steps (the history, each entry's event, the recomputed hash, the rebuilt log); `tests/test_chain.py` runs it against the fake chain on complete data and on tampered data. `tools/verify_audit.py` runs the same four steps against the API and any Sepolia node, with no key; `docs/chain/README.md` has the contract, the artifact, the measured gas and how to deploy.
- `pipeline/audit.py` is pure functions of public standards, tested against RFC 6962's test vectors and as properties with Hypothesis: the incremental root equals the full rebuild for any split into days, and consecutive days satisfy the consistency proof.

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
docker run --rm -p 8080:8080 -e CROWDTRUST_STORE=memory -e SERVICE_ROLE=public crowdtrust-api
```

`python tools/smoke.py --url http://localhost:8080` runs the five requests CD sends a new revision of the public service before it takes traffic. The weights of `ml/MODEL_MANIFEST.json`, when there is one, are downloaded into `ml/artifacts/` before the build and baked in; the container then reports their version in `/health` and in every score.

### Firestore

`CROWDTRUST_STORE=firestore` selects the hosted store; the project comes from `GOOGLE_CLOUD_PROJECT` and the credentials from the service account the instance runs as. The collections are the eleven of system design 4.1.4 (figure 4.3, table 4.3) plus `chain_batches`, the signed transactions the chain jobs settle. Each has one record class in `adapters/store.py`, data only (figure 4.5), and deterministic keys:

| Collection | Key | Record |
|---|---|---|
| `posts` | the post ID | `PostRecord`: the result, the vote totals in thousandths, the derived query fields (`voting_open`, `needs_votes`, `recheck_active`, `recheck_due`, `has_votes`), `history_seq`, the saved `word_explanation`, the check registered on it (`running_check_id`), the model failures in a row and their model version (`check_failures`, `failed_model_version`), and the fields the API never returns (`k_post`, `text_sha256`, `m_unrounded`). Made when the post's first check registers; `gate` is null until a check closes with a result |
| `checks` | the check ID, and `running__job:<name>` for the registration of a running job | `CheckRecord`: `post_id`, `status` (`running`, `done`, `failed`), `started_at`, `expires_at` (TTL, 7 days), `error`; a job's registration is a dictionary |
| `history` | `{post_id}__{seq}` | `HistoryEntry` |
| `votes` | `{post_id}__{uid}`; an anonymised vote a random key | `VoteRecord`, with `weight` and `reputation_at_cast` in thousandths |
| `users` | the uid | `UserRecord`, with the Beta counts `r` and `s` and `disabled_at`; or, once the account is deleted, a `Tombstone`: only `deleted_at` and `expires_at` (TTL) |
| `authors` | the handle | `AuthorRecord`, with `r` and `s` |
| `factcheck_cache` | the claim's hash | `CacheEntry`, TTL on `expires_at` |
| `day_anchors` | the Malaysian date | `DayAnchor` |
| `rate_limits` | `checks__<ip>`, `votes__<uid>`, `reports__<ip>`, `feedback__<uid>` | `RateLimitEntry`: the minute's and the day's start and count, TTL on `expires_at`, the end of the day |
| `feedback` | `{post_id}__{participant}` | `FeedbackRecord` |
| `reports` | `{post_id}__{digest}` | `ReportRecord`, TTL on `expires_at` |
| `chain_batches` | the batch ID | a dictionary |

The queries of the posts, the votes and the history use equality conditions and an order only, never a range (4.1.4); `latest_anchor_before` alone reads the newest `day_anchors` document before a day with a range on that one field, which needs no composite index. The recheck reads the active posts with votes first, earliest `recheck_due` first, then those without, 200 at most (FR-FC-5): a post due after today ends its page, so a page of posts with votes that are not due yet never hides a due one without votes. An account's votes come back newest first and a post's earliest first, ordered by the query. Three things are deployed with the database, from the repository root:

- the rules in `backend/firestore/firestore.rules`, which deny every client read and write (only the service reaches the database, NFR-SC-3): `firebase deploy --only firestore:rules`
- the composite indexes in `backend/firestore/firestore.indexes.json`, exactly the ones the queries use (`posts`: `needs_votes, crowd.n_eff, post.first_checked_at` and `recheck_active, has_votes, recheck_due`; `history`: `post_id, seq`, `chain_status, cause` and `day, cause`; `votes`: `post_id, cast_at` and `uid, cast_at` descending); a test holds the file to that list: `firebase deploy --only firestore:indexes`
- the TTL policy on `expires_at` in `checks` (a check 7 days after it registered, a job's registration after its lease), `reports` (30 days after the first report), `factcheck_cache` (as the fact-check module sets it), `rate_limits` (within 24 hours after the day's end) and `users` (a deleted account's tombstone, 24 hours after the deletion; an account's record has no `expires_at`): `gcloud firestore fields ttls update expires_at --collection-group=checks --enable-ttl`, and the same for the other four; CD's fourth step does it for all five

A document is read through `record_from` (`adapters/store.py`): fields a record does not know are dropped and fields a document lacks take their defaults, so a document written by an older or a newer version still reads (4.1.4: the database is not migrated). The objects inside a post (`post`, `gate`, `machine` and its author, `fact_check`, `score`, `crowd`, and each reason) are read the same way, from the list `POST_PARTS` beside it: a key that is not listed is dropped, so a revision that was rolled back still answers a post a newer one wrote; a field added after the first release is listed there with its default, and a test holds the list to the contract's objects. This covers a field that is added, never one that is renamed: after the first release the contract only adds (4.1.3). `MemoryStore` keeps documents the same way, so the same store tests cover it.

## Layout: the four layers of figure 4.1

The code is laid out as the system design draws it (chapter 4, figure 4.1): one package per layer, and dependencies point downwards only. `tests/test_layers.py` fails when an import points upwards, when HTTP appears outside the API layer, or when an external library is used outside its adapter.

| Layer (figure 4.1) | Package | What is in it | May import |
|---|---|---|---|
| API layer | `api/` | The only place with HTTP: the routes, the Error model, the caller's identity, the rate limits, CORS | every layer below |
| Service layer | `service/` | What each endpoint does, without HTTP | `pipeline/`, `adapters/` |
| Pipeline and modules | `pipeline/` | The module interfaces, the order of a check's steps and their time limits, the chain recorder | `adapters/` |
| Storage and external adapters | `adapters/` | One adapter per dependency: the store, the keys, Sepolia | none of the other layers |

`main.py` is the composition root: it builds the adapters, the pipeline, the chain recorder, the service and the API, in that order, and is the only module that knows all four layers. `settings.py`, `logs.py`, `metrics.py` and `times.py` are shared by every layer and import nothing of the layers.

### From the figures to the files

| In figures 4.4 and 4.5 | In the code |
|---|---|
| «module» Routes | `api/routes.py`: `create_api`, with `public_routes` and `internal_routes` |
| Error handler | `api/errors.py`: `STATUS` gives each error code its HTTP status; the handlers answer every failure with the `Error` schema, never 500 |
| RateLimiter | `api/rate_limiter.py`, with `client_ip`, the address the limits count |
| «interface» Verifier, «adapter» FirebaseVerifier | `api/verifier.py`, with the scheduler's OIDC check |
| Request and response models | `api/models.py`: one class per schema in `openapi.yaml` |
| Service | `service/service.py`: the facade, one method per public operation and per internal job |
| The five boxes of the service layer | `service/check.py` (Check), `posts.py` (Posts and history, with feedback and reports), `vote.py` (Vote), `account.py` (Account), `jobs.py` (Internal jobs); `explanation.py` is the word-level explanation (B.6); `leases.py` is the registration that keeps one run per job; a check is registered on its post by `check.py` |
| «stateless» Scoring | `service/scoring.py`: `compose`, `reasons`, `crowd_view`, and the rounding of B.9 |
| «module» PostId | `service/post_id.py`: `x:<status id>` and `text:<SHA-256>` |
| «record» Identity | `service/identity.py` |
| The error codes of the contract | `service/errors.py`: `ServiceError`, a code with no HTTP status |
| Reader, Gate, FactChecks, MachineScorer, Crowd and their records | `pipeline/interfaces.py`; the stubs are in `pipeline/stubs.py`; `pipeline/crowd_module.py` is `Crowd` over the repository's `crowd/` package |
| Pipeline | `pipeline/pipeline.py`: `read`, `run`, `lookup` and `explain`, each step under its time limit and the request's T (`pipeline/budget.py`); `pipeline/inference.py` is the one place of inference the prediction and the explanation share |
| ChainRecorder | `pipeline/chain_recorder.py`; `pipeline/audit.py` is the audit trail's arithmetic (the canonical form, the hashes, the RFC 6962 Merkle log) and `pipeline/verify.py` the outsider's four-step check |
| «interface» Store and the records | `adapters/store.py`: `Store` and `Transaction`, the records (`PostRecord`, `CheckRecord`, `HistoryEntry`, `VoteRecord`, `UserRecord`, `AuthorRecord`, `CacheEntry`, `DayAnchor`, `RateLimitEntry`, `FeedbackRecord`, `ReportRecord`; job registrations and chain batches are still dictionaries), `StoreUnavailable` and `EntryExists`; a test holds both stores to every method and parameter of the two protocols |
| «for tests» MemoryStore | `adapters/memory_store.py` |
| «adapter» FirestoreStore | `adapters/firestore_store.py`: transactions with retries, the queries; `firestore/` holds the rules (deny all) and the composite indexes, deployed with `firebase deploy` |
| «adapter» Keys | `adapters/keys.py` |
| Ethereum Sepolia JSON-RPC | `adapters/chain.py` (the port: `Chain`, `Record`, `NoChain`, `FakeChain`) and `adapters/ethereum.py` (`EthereumChain` on web3.py against `CrowdTrustAudit`: EIP-1559, fee bumps, the ABI from `docs/chain/`; it also reads the events for the outsider's check) |
| «record» Settings | `settings.py`: the values read from the environment (in production from `config/prod.env`), and every number chapter 4 marks "待确认", in one place |
| Observability (4.2.5) | `logs.py`: JSON log lines with a severity, for Cloud Logging; `metrics.py`: counters and log lines for degraded checks and failed external calls |

### One request, top to bottom

`POST /checks` for a post nobody has checked:

1. `api/routes.py`, `create_check`. FastAPI has validated the body against the contract, and `identity` has verified the token if one came. The route counts the request against the limits (30 checks a minute and 1,000 a day per IP, `RateLimiter` and `Store.hit`), turns the body into the plain record `CheckRequest`, and calls `Service.check`.
2. `service/check.py`, `Checks.check`. T = 15 s starts. The post gets its one ID (`post_id.py`). `Checks._register`, one transaction, reads the post and the check it points to: a post with a result is answered from the store, writing nothing; a check running within its lease is answered as running, for the client to poll; otherwise the new check and the pointer on the post are written.
3. `Checks._run_and_close`. `Pipeline.read` reads the post (a link X did not answer for, with `page_text`: the link's check closes failed and `Checks._check` starts again for the text's id); the author's record is read by key; `Pipeline.run` calls the gate, then the fact-check lookup and the machine score side by side under one N, each wait cut to what is left of T. Nothing is written.
4. `Checks._close`, one transaction: it reads the post and gives up if the post no longer points to this check. Otherwise `Posts.apply_score` blends the score (`Crowd.blend`, `Scoring.compose`), closes the history entry (`ChainRecorder.close`) and appends it (`append_history`); the post is written with the pointer cleared, and the check `done`.
5. Back in the route: 200 with the result. A check found running is answered 202 with `Location`.

A failure on the way is a `ServiceError` with one of the contract's codes, or an exception of a lower layer (`StoreUnavailable`, or anything a module throws); `api/errors.py` gives each its status.

### Where the code differs from the figures

- Figure 4.4 writes `check(request, identity, ip): (200 | 202, Check)`. `Service.check(request, identity)` returns the Check, and the route answers 200 when it is done and 202 otherwise: the service holds no HTTP status (4.1.2). It takes no IP, because the rate limits are counted in the API layer, as figure 4.1 draws them.
- `Service` hands each call to one of five use-case classes, one per box of figure 4.1's service layer, so that each box can be read on its own. The figure draws them as one class.
- `ChainRecorder` has figure 4.4's `post_key`, and its `entry_hash` inside `close`. `record_batch` takes the entries, and `record_day` the day's anchor, which `day_anchor` computes first: a batch is saved with its transaction hash before it is broadcast (4.2.2).
- `Crowd` has four operations beside the figure's three: `verdict` and `author_after`, the two other functions of `crowd/` that a settlement needs, and `is_new` and `vote_weight`, the new-account rule, which is the crowd module's (FR-VT-3, C.2).
- Figure 4.4's `Settings` lists `new_account_days`. C.2 says an account is new until a vote of it is settled, however long ago it registered, so there is no such setting.
- `Store` has figure 4.5's names: `transaction(fn)` runs `fn` in one transaction and runs it again on a conflict (a function rather than a context manager, so that it can be repeated); `get_*`/`put_*` by key for the post, user, author, check, vote, cache, anchor, feedback and report; `append_history(entry)`; `entries_of(post_id)`; `votes_of(uid)`; `posts_needing_votes(limit)`; `posts_due_for_recheck(day, limit)`; `hit(key, per_minute, per_day, now)`, which takes both windows' limits in one call and answers the refusal with its window and seconds.
- Figure 4.5's `anonymise_votes(uid)` is the service's per-vote routine, `Accounts.release_votes(uid)`, with the store's `delete_vote(post_id, uid)` and `put_vote` of the vote without its uid (which takes a random key): a vote on an open post changes the post and its history, which is the service's work, and each vote is one transaction. `get_user` returns a `UserRecord`, a `Tombstone` or None, and `put_tombstone` writes the tombstone (4.1.7).
- There is no `open_entry(post_id, day)`. The score writer needs the post's latest entry by key, `get_entry(post_id, history_seq)`, for its hash as the next entry's `prev_hash` as well, and that entry is the day's open one when there is one. `get_entry` and `put_entry` change an entry by its key; `put_entry` is used only for the open entry's votes, closing an entry and its chain status.
- `pending_entries(day)` is `pending_history(causes)`: the closed entries waiting for the chain, by cause, since first scores and verdicts go about every 15 minutes and vote entries once a day.
- The audit trail needs methods the figure does not list, with the meanings they had: `votes_of_post`, the registrations (`get_registration`, `put_registration`, `delete_registration`), the chain batches (`get_chain_batch`, `put_chain_batch`, `unfinished_chain_batches`), `history_on_day`, `history_closed_on`, `latest_anchor_before` and `first_history_day`.
- Table 4.3 indexes the history by `post_id + at` and `chain_status + at`. The code's indexes are `post_id + seq`, which is the same order, since an entry's number follows its time, and `chain_status + cause`, because `pending_history` asks by cause and the recorder sorts what it gets.
- Job registrations and chain batches are still dictionaries in the code's own documents (`checks/running__job:<name>`, `chain_batches`); table 4.3 keeps a job's in-flight batch on its registration. A check is the design's: `CheckRecord`, registered on the post.
- Table 4.3 and figure 4.3 list a `stage` on the check document; 4.1.3 says the steps are not recorded, and the code follows 4.1.3: the stage is worked out from `started_at` when a poller asks, and the document has no `stage`.
- C.6 writes the expired state as `expired`; 4.2.2 says it is derived by the clock and never written. The code writes `running`, `done` and `failed` only, and a running check past its lease is answered as `failed` with `service_unavailable`. A check that was answered failed that way and then closed late, with no other check taking it over, reads `done` afterwards: the close looks only at the pointer.
- The closing transaction of a check with a result writes three documents, not the four of line 1684: the author's record joins it with the settled fact-check, in a later step.
- The fact-check module's cache is the store's `get_cache` and `put_cache` behind the protocol `pipeline/interfaces.FactCheckCache`; the module decides what it keeps and for how long, and `main.create_app` hands it the store when it replaces its stub.
- `Keys` reads the environment variables that Cloud Run fills from Secret Manager when a revision starts (`infra/config.py`, 4.1.9), rather than calling Secret Manager itself; each service is bound only its own secrets.

## Constants (`settings.py`)

In production each of these comes from `config/prod.env` as an environment variable (`RECHECK_DAYS`, `NEW_ACCOUNT_CAP`, `CROWD_K`, `EXTERNAL_TIMEOUT_S`, `CHAIN_BATCH_SIZE`, `RECHECK_BATCH`, `CHECK_LEASE_S`, `MODEL_VERSION`, `LOG_LEVEL`, …; the full list is `infra/config.py`); unset, the value below applies, and a value that is not a number stops the start, so a wrong file never becomes a revision that takes traffic.

- New-account cap: a vote weighs at most 0.2 while no vote of the account has been settled by a fact-check (r = s = 0), however long ago it registered (FR-VT-3, C.2). Who is new and the weight are the crowd module's rule (`Crowd.is_new`, `Crowd.vote_weight`); the service passes the cap.
- Rate limits (4.1.7, C.2), each its own variable, since the user test shares one address: `CHECKS_PER_MINUTE` 30 and `CHECKS_PER_DAY` D = 1,000 per IP, shared with the explanation; `VOTES_PER_MINUTE` 10 and `VOTES_PER_DAY` 100 per account; `REPORTS_PER_MINUTE` 10 and `REPORTS_PER_DAY` 100 per IP; `FEEDBACK_PER_MINUTE` 10 per account.
- Crowd weight: k = 40 in g(n) = n / (n + k), set by the crowd simulation (F12, `crowd/README.md`).
- Fact-checks are looked up daily for 30 days after a post's first check; the recheck job takes 200 posts a run.
- History: changes from votes are one entry per post per day (FR-HS-2).
- Budgets: N = 2 s for oEmbed, and one N for the fact-check lookup and the model together, whose reasons come with it; the gate's limit is 1.0 s (its budget in figure 4.16 is 0.3 s). T = 15 s for the whole of `POST /checks` and for the word-level explanation. Leases: 60 s for a check, 15 min for a job.
- Progress (4.1.3, B.3): the typical time of each step a poller sees, from figure 4.16 and 4.2.1, to be measured: reading 0.74 s (one oEmbed call), checking the claim 0.3 s (the gate's budget; no baseline), finding fact-checks 0.4 s (the model's typical time, the only baseline of the pair that runs side by side). Scoring, the last step, lasts until the check closes, so it has no time of its own.
- `check_failed` (table 4.9, B.2): after 3 checks of a post in a row whose model score did not arrive under one model version. 503s ask for 1 s (store), 5 s (service) or 300 s (maintenance).
- Firestore (`adapters/firestore_store.py`): a transaction is attempted five times, with pauses of 0.2, 0.4, 0.8 and 1.6 s (±50 %) between attempts.
- Chain: 100 records a transaction; a transaction not mined within 30 minutes is replaced with the same nonce and fees a quarter higher per attempt; 10 s a call; a warning when the wallet holds less than 0.05 ETH (table 4.10). `AUDIT_HMAC_KEY`, `CHAIN_RPC_URL`, `CHAIN_CONTRACT_ADDRESS` and `CHAIN_PRIVATE_KEY` come from the environment (`.env.example`; the three secrets and `FACTCHECK_API_KEY` are read once at start-up by `adapters/keys.py`); the chain id is Sepolia's, 11155111. A set `CHAIN_RPC_URL` selects `EthereumChain`, otherwise `NoChain` sends nothing.
