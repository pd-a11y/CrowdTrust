# Runbook

System design 4.2.5: the five things to know when the service is running. The deployment itself is `docs/setup/deployment.md`; the end of the project `docs/decommissioning.md`.

## 1. On call

During user testing, alerts (table 4.10) go to the Extension and Backend Lead, second the Coordinator and Test Lead; a response within an hour between 09:00 and 23:00 Malaysian time (to be confirmed). Where to look:

- Cloud Run → `crowdtrust-api` → Metrics (requests, latency, instances, 5xx) and Revisions (what runs, since when, from which commit).
- Cloud Logging, `resource.type="cloud_run_revision"`: the service's lines are JSON. `jsonPayload.status>=500` for failures; `jsonPayload.event="external_failure"` for oEmbed, the fact-check API or the RPC provider; `jsonPayload.event="chain_balance_low"` for the wallet; the `RunSummary` the scheduled jobs log for the backlog of pending entries and of rechecks.
- Cloud Scheduler: the three jobs' last runs and failures.

## 2. Maintenance mode

For work that must stop writes (a database restore, a contract change). Every public route answers 503 with `Retry-After: 300`, the panel shows "busy", the internal routes and `/healthz` go on.

```bash
gcloud run services update crowdtrust-api --region asia-southeast1 --update-env-vars MAINTENANCE_MODE=true
```

Back with `MAINTENANCE_MODE=false`. A merge meanwhile deploys the value in `config/prod.env`, so set it there too when the mode must outlast one.

## 3. Rollback

Traffic back to the previous revision; nothing is rebuilt.

```bash
gcloud run revisions list --service crowdtrust-api --region asia-southeast1
```

```bash
gcloud run services update-traffic crowdtrust-api --region asia-southeast1 --to-revisions <revision>=100
```

The next merge to `main` deploys again and takes the traffic; fix forward with a pull request. The database's rules and indexes are not rolled back by this (they are files in the repository: revert them in the same pull request).

## 4. Key rotation

- The fact-check API key, the RPC URL, the HMAC key: add a version in Secret Manager, then deploy any revision (a merge, or `gcloud run services update … --update-env-vars DEPLOYED_AT=$(date +%s)`); the service reads secrets once at start. Rotating the HMAC key changes every post's pseudonym: the old events on the chain stay valid for the days they cover, the new ones use the new keys, and the outsider's check needs both (4.1.8).
- The signing key: the contract's recorder is immutable, so a new key means a new contract: `python chain/deploy.py` with the new key, the address into `config/prod.env` and `docs/chain/README.md`, the key into `chain-private-key`.

## 5. Incidents

Each alert handled leaves a file in `docs/incidents/` (`YYYY-MM-DD-<slug>.md`): the timeline, the cause, what was done, what changes. These are the evaluation chapter's material.
