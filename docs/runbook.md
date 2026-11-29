# Runbook

System design 4.2.5: the six things to know when the service is running. The deployment itself is `docs/setup/deployment.md`; the end of the project `docs/decommissioning.md`.

## 1. On call

During user testing, alerts (table 4.10) go to the Extension and Backend Lead, second the Coordinator and Test Lead; a response within an hour between 09:00 and 23:00 Malaysian time (to be confirmed). Where to look:

- Cloud Run → `crowdtrust-api` (the public service: the routes the clients call) and `crowdtrust-jobs` (the internal service: the three routes Cloud Scheduler calls) → Metrics (requests, latency, instances, 5xx) and Revisions (what runs, since when, from which commit).
- Cloud Logging, `resource.type="cloud_run_revision"`: the service's lines are JSON. `jsonPayload.status>=500` for failures; `jsonPayload.event="external_failure"` for oEmbed, the fact-check API or the RPC provider; `jsonPayload.event="chain_balance_low"` for the wallet; the `RunSummary` the scheduled jobs log for the backlog of pending entries and of rechecks.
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
