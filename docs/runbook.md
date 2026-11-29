# Runbook

System design 4.2.5: the seven things to know when the service is running. The deployment itself is `docs/setup/deployment.md`; the end of the project `docs/decommissioning.md`.

## 1. On call

During user testing, alerts (table 4.10) go to the Extension and Backend Lead, second the Coordinator and Test Lead; a response within an hour between 09:00 and 23:00 Malaysian time (to be confirmed). Where to look:

- Cloud Run → `crowdtrust-api` (the public service: the routes the clients call) and `crowdtrust-jobs` (the internal service: the three routes Cloud Scheduler calls) → Metrics (requests, latency, instances, 5xx) and Revisions (what runs, since when, from which commit).
- Cloud Logging, `resource.type="cloud_run_revision"`, in the log bucket `crowdtrust-logs` (asia-southeast1, kept 30 days), where the `_Default` sink writes (in Logs Explorer, refine the scope to that bucket's storage): the service's lines are JSON (`backend/README.md` lists every field).
  - Requests: `jsonPayload.status>=500` for failures; `jsonPayload.post_id="x:…"` for the checks of one post; `jsonPayload.calls.errors` for the external calls that failed in a request, by dependency.
  - `jsonPayload.event="external_failure"` (`dependency`: `oembed`, `fact_check_tools`, `auth`, `chain`) for the outside services; `"degraded_check"` and `"check_done"` for the share of degraded checks; `"check_failed"` for a post the model fails on (`post_id`, `model_version`); `"rate_limited"` (`limit`, `window`) and `"checks_daily_limit"` for the rate limits; `"client_recognition_failures"` (`count`, `client_version`) for the posts the extension failed to recognise, the sign that X changed its pages (alert: a sum of `count` above 5 within an hour).
  - `jsonPayload.event="run_summary"`, one per scheduled run, with `job`: `pending` and `oldest_pending_seconds` for the chain backlog (alert at 7200), `balance_wei` and `balance_days_left` for the wallet, `due_left` for the recheck backlog (alert above 200). `jsonPayload.event="chain_balance_low"` (`reason`: `threshold` or `runway`) for the wallet's warning.
- Cloud Scheduler: the three jobs' last runs and failures.

## 2. Maintenance mode

For work that must stop writes (a database restore, a contract change). Every public and internal route answers 503 with `Retry-After: 300`, on both services; the panel shows "busy"; `/health` goes on answering, since it is the platform's probe. The three Cloud Scheduler jobs are paused first, or they would be retried against a service that refuses them and "no writes" would not hold (4.2.5).

```bash
infra/maintenance.sh on
```

It pauses `crowdtrust-recheck`, `crowdtrust-chain-batch` and `crowdtrust-chain-daily`, then sets `MAINTENANCE_MODE=true` on `crowdtrust-api` and `crowdtrust-jobs` (`gcloud run services update <service> --update-env-vars MAINTENANCE_MODE=true`: a new revision of the same image, no build). Back with `infra/maintenance.sh off`, which sets it to `false` on both, then resumes the jobs. A merge meanwhile deploys the value in `config/prod.env`, so set it there too when the mode must outlast one.

The switch is a new revision, and a new revision gets the traffic only while the service's traffic follows its latest revision, as it does after a deployment that finished. After a rollback (section 3), or a deployment that stopped half-way, the traffic is pinned to an older revision and the switch would not reach it: the script then stops before it changes anything and names the service. Send the traffic to the latest revision first, once you are sure of that revision (`gcloud run services update-traffic <service> --region asia-southeast1 --to-latest`), or deploy, and run the script again.

## 3. Rollback

Traffic back to the previous revision of both services, which every merge deploys together from one image (4.2.5); nothing is rebuilt. For each of `crowdtrust-api` and `crowdtrust-jobs`:

```bash
gcloud run revisions list --service <service> --region asia-southeast1
```

```bash
gcloud run services update-traffic <service> --region asia-southeast1 --to-revisions <revision>=100
```

The CD run's summary prints both commands with the services' names. The next merge to `main` deploys again and takes the traffic; fix forward with a pull request. The database's rules and indexes are not rolled back by this (they are files in the repository: revert them in the same pull request).

## 4. Key rotation

Which service reads which key (4.1.7): `crowdtrust-api` reads `audit-hmac-key` and `factcheck-api-key`; `crowdtrust-jobs` reads all four, so `chain-private-key` and `chain-rpc-url` never reach the public process. Neither service starts without the HMAC key when it uses Firestore.

- The fact-check API key, the RPC URL, the HMAC key: add a version in Secret Manager, then deploy a revision of every service that reads it (a merge, or `gcloud run services update <service> … --update-env-vars DEPLOYED_AT=$(date +%s)`); a service reads its secrets once at start. Rotating the HMAC key changes every post's pseudonym: the old events on the chain stay valid for the days they cover, the new ones use the new keys, and the outsider's check needs both (4.1.8).
- The signing key: the contract's recorder is immutable, so a new key means a new contract: `python chain/deploy.py` with the new key, the address into `config/prod.env` and `docs/chain/README.md`, the key into `chain-private-key`.

## 5. Incidents

Each alert handled leaves a file in `docs/incidents/` (`YYYY-MM-DD-<slug>.md`): the timeline, the cause, what was done, what changes. These are the evaluation chapter's material.

## 6. Correcting a wrongly matched fact-check

A "Report a problem" with the option `different_claim` says a fact-check was matched to a post about another claim. The report changes nothing by itself (the panel says so); the team checks it first (4.2.5, UC-14).

1. Check the report. The reports are in the `reports` collection (one document per post and report, kept 30 days). Open the post (`GET /posts/{post_id}`) and the fact-check's `review_url`, and decide whether the fact-check reviewed the post's claim. If it did, nothing is corrected.
2. Sign in with your own Google account, the one with the project's administrator role (C.2: administrative work is done with a personal account), and set the project:

   ```bash
   gcloud auth application-default login
   export GOOGLE_CLOUD_PROJECT=<the project of config/prod.env's GCP_PROJECT_ID>
   ```

   Run from a shell without the service's variables (no `CROWDTRUST_STORE` or `AUDIT_HMAC_KEY` of your own): the script loads production's settings itself.
3. See what the correction would do; nothing is written:

   ```bash
   python tools/correct_fact_check.py <post_id> --env config/prod.env
   ```

   It prints the verdict, the score now and after (the blended index), how many voters' results and whether the author's record it would take back, and the day voting reopens. It exits 1, writing nothing, when the post has no verdict this service settled.
4. Run it:

   ```bash
   python tools/correct_fact_check.py <post_id> --env config/prod.env --yes
   ```

   One transaction writes a history entry of cause `correction` (4 on the chain; the next batch run sends it), puts the score back to the blended index, takes back the voters' and the author's settled reputation, adds the fact-check to the post's excluded claims (a later recheck that finds it stores nothing found) and keeps voting closed until the next Malaysian day, so the day still has one votes entry (I5). The recheck goes on for the rest of the thirty days.
5. Record the incident in `docs/incidents/` (section 5): the report, what you checked, the post, the script's output, and the time.

The script writes through the store with your credentials, not through the API: the Data Access audit logs of Firestore record the writes under your account (C.2). Maintenance mode (section 2), which holds the routes, does not hold the script, and none is needed: the correction is one transaction, so a vote or a recheck on the same post comes either before it or after it. The script needs no key: the pseudonym comes from the post's history.

## 7. Removing an author's record or a pasted text

UC-12 (4.1.7, table 4.4, C.2): an author asks for their record to go, or a report asks for a pasted text to go. It is done within 21 days of receiving the request, by one of the two administrators, with a personal account; the Data Access audit logs record the writes under that account.

Checking an author's request. The author posts, publicly on their own account, the fixed sentence "Please remove my CrowdTrust record.", then sends Report a problem with Something else and the link of that post in the note. Read the proof post the way the system reads a post, through oEmbed:

```bash
curl -s "https://publish.twitter.com/oembed?url=<the proof post's link>"
```

Two things must hold: `author_url` is the account whose record is to be removed, and `html` contains the sentence. A post that is not public gives no answer, so the request cannot be checked; ask nothing more of the author, since the team does not reply to requests. Without both, nothing is removed: anyone could otherwise erase the record of an author with a poor one. A pasted text needs no proof post (table 4.4): the report itself names the text.

Running the removal. From a plain shell (no `CROWDTRUST_STORE` of its own), signed in with `gcloud auth application-default login` and with `GOOGLE_CLOUD_PROJECT` set to the project, first without `--yes`, which only reads and prints the posts, their history entries and votes, and the writes each takes:

```bash
python tools/erase.py author <handle> --env config/prod.env
```

then the same with `--yes`. For a pasted text, `post <post_id>` (the `text:` id the report names) in place of `author <handle>`. The author's tombstone, `{handle, removed}`, is written first; then each post is erased in one transaction: its history entries become tombstones that keep their leaves in the Merkle log, and its document, its `k_post` and its votes are deleted. A post too large for one transaction (2E + V + 1 writes above 500: E history entries, V votes) is printed and not erased; the exit status is then 1. A run that stops half-way is run again: it writes the same tombstone and finds only the posts not yet erased.

The script writes through the store, not through the API, so maintenance mode (section 2), which holds the routes, does not hold it, and it needs none: each post is erased in one transaction, which a vote or a check of the same post either precedes or follows, and the author's tombstone is written before any post, so a check meanwhile already scores the author as removed.

Afterwards. Run the removal once more without `--yes`: it must report 0 posts. A check of one of the author's posts that was running during the removal can leave that post behind, and the same command with `--yes` erases it. Then run the outsider's check (`tools/verify_audit.py`) on any other post, with `--day` yesterday: every step passes, and step 4 prints the erased entries of each day and in all. The removed posts answer 404; a later check of one of them starts again with a new `k_post`, so a new pseudonym and history, and scores the author as removed. The events already on the chain stay; nobody can tie them to the post once its `k_post` is gone. The removal is complete once the backups' and PITR's retention has passed (4.2.5). Record the request and the run in `docs/incidents/`; the author may then delete the proof post.
