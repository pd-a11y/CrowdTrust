# Runbook

System design 4.2.5 and appendix C.8: the runbook states nine things, sections 1 to 9 in the design's order: on call, maintenance mode, rollback, key rotation, incidents, correcting a wrongly matched fact-check, a personal-data breach, voiding a group of suspicious accounts, and removing an author's record. Sections 10 and 11 are what the design describes beside the nine, the ways back after lost or damaged data: restoring the database, and repairing documents from point-in-time recovery. The deployment itself is `docs/setup/deployment.md`; the drills before the user test `docs/drills.md`; the end of the project `docs/decommissioning.md`.

## 1. On call

During user testing, alerts (table 4.10) go to the Extension and Backend Lead, second the Coordinator and Test Lead; the person on call answers within an hour between 09:00 and 23:00 Malaysian time (C.8). Who is on call when, by name, is the rota that readiness item 8 confirms (`docs/readiness.md`); it is kept outside the repository, as the members' addresses are. `infra/06-monitoring.sh` makes them (`docs/setup/deployment.md`, step 9) and sends each to every notification channel of the project: the email channels and the console's mobile app. The two alerts of the user test are created off: `infra/06-monitoring.sh user-test on` when the user test starts, `off` when it ends.

| Alert (`CrowdTrust: …`) | Fires when | Look at | Answered in |
|---|---|---|---|
| 5xx share above 1% | more than 1% of the public service's answers are 5xx within 5 minutes | Cloud Run, Metrics; the request lines with `jsonPayload.status>=500`; section 3 if it began with a deployment | sections 1 and 3 |
| p95 of POST /checks above 10 s | the 95th percentile of `POST /checks` is over 10 s within 15 minutes; it is taken from the request line's `ms`, since Cloud Run's own latency metric has no path | the request lines of `/checks` and their `calls`, by dependency | section 1 |
| external calls failing | more than 10 `external_failure` events of one `dependency` within 15 minutes | `jsonPayload.event="external_failure"` | section 1 |
| degraded checks above 20% | `degraded_check` events are more than a fifth of the `POST /checks` request lines within an hour | `"degraded_check"` (`kind`) and `"external_failure"` | section 1 |
| chain entry pending over 2 hours | a chain run's summary has `oldest_pending_seconds` above 7200 | the chain jobs' `run_summary`; the wallet | section 1 |
| wallet balance low | any `chain_balance_low` event (`reason`: under 0.05 ETH, or under 14 days at the last week's spending) | the chain jobs' `run_summary`: `balance_wei`, `balance_days_left`; top the wallet up | section 1 |
| scheduled job failing after its retries | more than 3 failed attempts of one Cloud Scheduler job within an hour | Cloud Scheduler's last runs; the internal service's lines | section 1 |
| recheck backlog above K | a recheck run ends with `due_left` above K (`RECHECK_BATCH`, 200) | the recheck's `run_summary` | section 1 |
| Firestore use above 80% of the free allowance | over the last 24 hours, one database's reads above 40,000, or its writes or deletes above 16,000 | Firestore, that database's Usage | section 1 |
| public service at 3 instances | the public service at `CLOUD_RUN_MAX_INSTANCES` for 10 minutes | Cloud Run, Metrics (instances) | section 1 |
| requests refused for lack of an instance | any 429 "no available instance" of Cloud Run within 5 minutes | Cloud Run's request log; Metrics | section 1 |
| rate_limited answers (user test only) | any `rate_limited` event | `limit` and `window`; the limits in `config/prod.env` | section 1 |
| a post became check_failed | any `check_failed` event within an hour | `post_id` and `model_version` | section 1 |
| more than 80 new checks a day | over 24 hours, more than 80 `check_done` events with `from_cache` false (the recheck's capacity, 4.2.1) | `"check_done"`; the recheck backlog follows | section 1 |
| clients failing to recognise posts | more than 5 `client_recognition_failures` reports within an hour, or one report whose `count` is above 5 | `client_version`: a release, or X changed its pages | section 1 |
| suspicious votes reported | any `suspicious_votes` event | section 8 | section 8 |
| GET /health failing (user test only) | the uptime check of the public service, made every 5 minutes, fails from more than one location for 10 minutes | Cloud Run, Revisions and Metrics; section 3 if it began with a deployment | sections 1 and 3 |

The monthly budget sends its email at 50%, 90% and 100% of the actual spend and at 100% of the forecast, to the billing account's administrators and to the project's email channels, the first five: a budget takes no other kind of channel, so it does not reach the console's mobile app.

Three more, for things that should not happen at all (not rows of table 4.10):

| Alert (`CrowdTrust: …`) | Fires when | Look at | Answered in |
|---|---|---|---|
| the daily report failed | any `daily_report_failed` event | compute the report by hand (section 8) and report the defect | section 8 |
| the TTL missed rate-limit records | any `expired_rate_limits_deleted` event | the TTL policy on `rate_limits` (Firestore, TTL) | section 1 |
| an unhandled error | any `unhandled_error` event | its `kind`; the request lines at 503 | section 1 |

The nightly audit check is not an alert policy: it is the GitHub Actions workflow "Nightly audit check" (`.github/workflows/audit-nightly.yml`), which runs the outsider's check of `docs/chain/README.md` every night at 01:30 Malaysian time, on the contract in use, and a failed run is its alarm. GitHub sends the failure of a scheduled run to the person who last changed the workflow's schedule, so the person on call watches the repository's Actions tab as well. The run's summary has the steps' lines: a failed step 1 to 3 names the example post's entry, a failed step 4 the day whose root differs, or for which the contract holds more than one root (the service records a day's root once on a contract); a day "not closed yet" means the daily job did not anchor it (Cloud Scheduler's last runs, the chain jobs' `run_summary`). A summary that says the check stopped before its steps, with "the chain could not be read" in the run's log, means the Sepolia node refused a query or did not answer: when the node's plan takes fewer blocks in one query than the check asks for, set `CHAIN_LOG_SPAN` in `config/prod.env` (`docs/chain/README.md`, "Checking the record"); when the line says HTTP 429 on every attempt, the node refused GitHub's machine for its rate, whatever the check's pace, and says nothing about the record: run the workflow again from the Actions tab, which takes another machine. Each failure is an incident (section 5), and the readiness list's item 10 starts again from zero (`docs/readiness.md`).

What the alerts miss, and what they only approximate:

- Recognition failures: table 4.10 asks for more than 5 within an hour, but an alert cannot add up the `count` of the reports, so three reports of two posts each (six in all) raise nothing.
- The alerts on a job's own line (the chain's backlog, the wallet's balance, the recheck's backlog) look back over a little more than the time between two runs, 20 minutes and two and a half hours, so each is one incident and one mail until a run finds it over; it closes up to that long after that run.
- Availability: "two failures in a row" has no direct form. The alert is Google's sample policy for an uptime check: more than one checker location failing, for 10 minutes, which is two checks in a row. A failure only one location sees raises nothing.
- The scheduled jobs: failed attempts are counted by job, not by run, within one hour. A run that is lost failed four times, once and then its three retries. With the jobs' settings (`infra/04-scheduler.sh`: waits of 1, 2 and 4 minutes, by Cloud Scheduler's rule of doubling; each attempt at most 15 minutes, `CLOUD_RUN_JOBS_TIMEOUT`) the four failures fall within 52 minutes at the longest, so the hour holds them; a longer time limit or longer waits would need a longer window. For the chain batch, which runs every 15 minutes, four failed attempts of several runs within the hour raise the alert too, though each of those runs got through in the end.
- Firestore's use and the new checks a day: the design counts both by the day (the free allowance is a day's), the alerts over the last 24 hours. Such an alert can come before the day's own count reaches its number, never after.
- The Firestore alert counts each database apart, against the free allowance's numbers. The allowance is the first database's (section 10): for a database made later, such as one restored from a backup, the alert tells the volume only, since that one is billed from its first read.

Each alert handled is recorded as section 5 says.

Where to look:

- Cloud Run → `crowdtrust-api` (the public service: the routes the clients call) and `crowdtrust-jobs` (the internal service: the three routes Cloud Scheduler calls) → Metrics (requests, latency, instances, 5xx) and Revisions (what runs, since when, from which commit).
- Cloud Logging, `resource.type="cloud_run_revision"`, in the log bucket `crowdtrust-logs` (asia-southeast1, kept 30 days), where the `_Default` sink writes (in Logs Explorer, refine the scope to that bucket's storage): the service's lines are JSON (`backend/README.md` lists every field).
  - Requests: `jsonPayload.status>=500` for failures; `jsonPayload.post_id="x:…"` for the checks of one post; `jsonPayload.calls.errors` for the external calls that failed in a request, by dependency.
  - `jsonPayload.event="external_failure"` (`dependency`: `oembed`, `fact_check_tools`, `auth`, `chain`) for the outside services; `"degraded_check"` and `"check_done"` for the share of degraded checks; `"check_failed"` for a post the model fails on (`post_id`, `model_version`); `"rate_limited"` (`limit`, `window`) and `"checks_daily_limit"` for the rate limits; `"client_recognition_failures"` (`count`, `client_version`) for the posts the extension failed to recognise, the sign that X changed its pages (alert: more than 5 reports within an hour, or one report of more than 5).
  - `jsonPayload.event="suspicious_votes"` (`day`, `post_id`, `votes`, `new_share`, `surge`, `concentration`, `same_email_accounts`): one line per post the daily report listed (table 4.10, alert above 0); section 8 says what to do. `"accounts_voided"` (`accounts`, `votes_released`) for each voiding run. `"daily_report_failed"` (`kind`): the report broke and the day was anchored without it; compute it by hand (`tools/void_accounts.py report <day>`, section 8) and report the failure as a defect.
  - `jsonPayload.event="run_summary"`, one per scheduled run, with `job`: `pending` and `oldest_pending_seconds` for the chain backlog (alert at 7200), `balance_wei` and `balance_days_left` for the wallet, `due_left` for the recheck backlog (alert above 200). `jsonPayload.event="chain_balance_low"` (`reason`: `threshold` or `runway`) for the wallet's warning.
- Cloud Scheduler: the three jobs' last runs and failures.

Reports of a problem. "Report a problem" is the operations channel (4.1.6): fact-checks matched to the wrong post, broken links, and authors asking for their record to go. Nothing alerts on them, so during the user test the person on call reads them once each on-call day, signed in as in section 6, step 2; the script only reads:

```bash
python tools/reports.py --env config/prod.env --since <the last day you read them>
```

It prints one line per report, newest first: the day it was first sent, the post, the option, how many times the same report came, and the note (`--option different_claim`, `broken_link` or `other` keeps one option). A `different_claim` goes to section 6. An `other` that asks for an author's record or a pasted text to go goes to section 9, and must be done within 21 days of the report (4.1.7); a report itself is kept only 30 days (table 4.4), so write the day it was received into the incident record when you take it on (without the handle or the link, `docs/incidents/README.md`).

## 2. Maintenance mode

For work that must stop writes (a database restore, a contract change). Every public and internal route answers 503 with `Retry-After: 300`, on both services; the panel shows "busy"; `/health` goes on answering, since it is the platform's probe. The three Cloud Scheduler jobs are paused first, or they would be retried against a service that refuses them and "no writes" would not hold (4.2.5).

```bash
infra/maintenance.sh on
```

It pauses `crowdtrust-recheck`, `crowdtrust-chain-batch` and `crowdtrust-chain-daily`, then sets `MAINTENANCE_MODE=true` on `crowdtrust-api` and `crowdtrust-jobs` (`gcloud run services update <service> --update-env-vars MAINTENANCE_MODE=true`: a new revision of the same image, no build). Back with `infra/maintenance.sh off`, which sets it to `false` on both, then resumes the jobs that are paused (Cloud Scheduler pauses only a running job and resumes only a paused one, so the script reads each job's state first and leaves the others as they are). `infra/maintenance.sh public-on` is for the end of the project (`docs/decommissioning.md`, step 2): `MAINTENANCE_MODE=true` on `crowdtrust-api` alone, no job paused, so that the internal service still closes the last day; `off` undoes it too. A merge meanwhile deploys the value in `config/prod.env`, so set it there too when the mode must outlast one.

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

No rollback goes back across the change to one tree a day (4.1.8.7, API version 1.15.0): a revision from before it cannot read the day anchors that later revisions write, and it records on the contract it was deployed with. A fault after that change is fixed forward.

## 4. Key rotation

Which service reads which key (4.1.7): `crowdtrust-api` reads `factcheck-api-key`; `crowdtrust-jobs` reads all three, so `chain-private-key` and `chain-rpc-url` never reach the public process. A post's pseudonym is random and kept with the post (4.1.8.5): no key stands behind it, and a service starts with none of the three.

- The fact-check API key, the RPC URL: add a version in Secret Manager, then deploy a revision of every service that reads it (a merge, or `gcloud run services update <service> … --update-env-vars DEPLOYED_AT=$(date +%s)`); a service reads its secrets once at start. Each key is its provider's, so a new one is made there first, and the old one is deleted there once nothing uses it any more, or whoever saw it can still use it: the fact-check API key in the console's Credentials (`docs/setup/README.md`, step 12), the RPC URL's at the node's provider. The nightly audit check has a URL of its own, the Actions secret `SEPOLIA_RPC_URL`. While it holds the same key as `chain-rpc-url`, or when nobody knows which key it holds (GitHub never shows a secret's value), it takes the new URL before the old key is deleted. When it holds another provider's key (`docs/setup/README.md`, step 18) and that key leaked, the key is made anew at that provider in the same way. A run whose log shows a key has its logs deleted (the run's page on the Actions tab, *Delete all logs*).
- The signing key: the contract's recorder is immutable, so a new key means a new contract (`docs/chain/README.md`, "After a restore or a new signing key"): `python chain/deploy.py` with the new key, the RPC URL and the key pasted with `read -rs` and the new contract's source then verified on the explorer (`docs/chain/README.md`, "Deploying a contract", steps 2 and 4), the key into `chain-private-key`, and one pull request that sets the new contract's address and deployment block in `config/prod.env`, `CHAIN_CONTRACT_ADDRESS` and `CHAIN_FIRST_BLOCK` together, adds its row to the table of contracts in `docs/chain/README.md`, the old row "replaced on" the day of the change, and points the root `README.md`'s link and check command at the new contract and its block (`tests/deploy/test_contract_in_use.py` fails until they agree). It is a contract change, so it is done in maintenance mode (section 2): with the jobs paused, nothing is sent until the revisions that use the new contract run. The nightly audit check then reads the new contract alone. The new contract's first day is the day of its first `DayRecorded` event, and the old contract's last day the day before it: once that event is mined, both days go into the table. The old contract's events stay valid for the days they cover, and it is checked on its own, from its own deployment block, with a day it holds:

  ```bash
  python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> --contract <the old contract> --from-block <its deployment block> https://x.com/<user>/status/<id> --day <a day it holds>
  ```

## 5. Incidents

4.2.5, C.8: each alert handled leaves a record in `docs/incidents/`, and so does each operation of sections 6 to 11 and each drill (`docs/drills.md`): the timeline, in Malaysian time, the cause, what was done, and what follows. `docs/incidents/README.md` says how a record is named, what each kind adds, and what a record never holds (an email, an IP address, a removed author's handle or text). The records are the evaluation chapter's material. A record is a pull request like any other change; during a restore (section 10) it waits until the restore's own pull request is merged.

## 6. Correcting a wrongly matched fact-check

A "Report a problem" with the option `different_claim` says a fact-check was matched to a post about another claim. The report changes nothing by itself (the panel says so); the team checks it first (4.2.5, UC-14).

1. Check the report. `python tools/reports.py --env config/prod.env --option different_claim` lists them (section 1; one document per post and report, kept 30 days). Open the post (`GET /posts/{post_id}`) and the fact-check's `review_url`, and decide whether the fact-check reviewed the post's claim. If it did, nothing is corrected.
2. Sign in with your own Google account, the one with the project's administrator role (C.2: administrative work is done with a personal account), and set the project:

   ```bash
   gcloud auth application-default login
   export GOOGLE_CLOUD_PROJECT=<the project of config/prod.env's GCP_PROJECT_ID>
   ```

   Run from a shell without the service's variables (no `CROWDTRUST_STORE` of your own): the script loads production's settings itself.
3. See what the correction would do; nothing is written:

   ```bash
   python tools/correct_fact_check.py <post_id> --env config/prod.env
   ```

   It prints the verdict, the score now and after (the blended index), how many voters' results and whether the author's record it would take back, and the day voting reopens. It exits 1, writing nothing, when the post has no verdict this service settled.
4. Run it:

   ```bash
   python tools/correct_fact_check.py <post_id> --env config/prod.env --yes
   ```

   One transaction writes a history entry of cause `correction` (4 on the chain; the next batch run sends it), puts the score back to the blended index (first dropping the votes of accounts voided since the verdict, `votes_voided` in the output: section 8), takes back the voters' and the author's settled reputation, adds the fact-check to the post's excluded claims (a later recheck that finds it stores nothing found) and keeps voting closed until the next Malaysian day, so the day still has one votes entry (I5). The recheck goes on for the rest of the thirty days.
5. Record the incident in `docs/incidents/` (section 5): the report, what you checked, the post, the script's output, and the time.

The script writes through the store with your credentials, not through the API: the Data Access audit logs of Firestore record the writes under your account (C.2). Maintenance mode (section 2), which holds the routes, does not hold the script, and none is needed: the correction is one transaction, so a vote or a recheck on the same post comes either before it or after it. The script needs no key: the entry takes the post's pseudonym from the post document.

## 7. A personal-data breach

4.2.5: personal data held by the service (table 4.4) reached, or may have reached, someone it was not meant for. The design gives the steps and the deadlines of the PDPA's 2024 amendment (Personal Data Protection Commissioner, 2025):

1. Maintenance mode on (section 2), so that nothing more is written while the rest is done:

   ```bash
   infra/maintenance.sh on
   ```

2. Rotate the keys (section 4). Which of them depends on what leaked; what each rotation does:
   - the fact-check API key (`factcheck-api-key`) and the node's address (`chain-rpc-url`): a new key is made at its provider, a new version in Secret Manager replaces the old one and the next revision reads it, the Actions secret `SEPOLIA_RPC_URL` takes the new address unless it holds another provider's key, and only then is the old key deleted at its provider;
   - the signing key (`chain-private-key`): the contract's recorder is immutable, so a new signing key means a new contract (`python chain/deploy.py`, its address and deployment block in `config/prod.env`, `docs/chain/README.md` and the root `README.md`, and the old contract checked on its own, as section 4 says); the old contract's events stay valid for the days they cover.

   No key stands behind a post's pseudonym, which is random and kept with the post (4.1.8.5), so there is none to rotate for it.
3. Tell the Personal Data Protection Commissioner within 72 hours.
4. Where the breach causes or may cause significant harm to the people whose data it is, tell them too, within seven days after telling the Commissioner.
5. Record it (section 5): what leaked, from where and when, which keys were rotated, and when the Commissioner and the people concerned were told.

Section 2 ends maintenance mode once the keys are rotated.

What the design leaves open, for a person to settle before the user test (readiness item 8, `docs/readiness.md`):

- who tells the Commissioner, and through which form, as the Commissioner's own guidance gives it;
- who judges whether the breach causes or may cause significant harm, and so whether the people concerned are told.

## 8. Voiding a group of suspicious accounts

4.1.7, C.2: the daily job, when it closes the previous day's votes, computes a report of suspicious votes per post, and each post it lists is one `suspicious_votes` line (section 1), which the alert of table 4.10 counts. Nothing happens to the votes by itself: the person on call checks the report and decides. The thresholds are `REPORT_*` in `config/prod.env` (provisional; the design gives none).

1. Read the alert's lines: the day, the post and the four quantities. `new_share` is the share of that day's votes from accounts with no settled vote; `surge` the day's votes over the post's earlier daily rate; `concentration` the share on the larger side; `same_email_accounts` how many of the day's voters share an email once a Gmail address loses its dots.
2. Sign in with your own account and set the project, as in section 6, step 2. Print the day's report with its account groups; nothing is written:

   ```bash
   python tools/void_accounts.py report <day> --env config/prod.env
   ```

   For each listed post it prints the quantities, `new_on_majority` (the new accounts on the side most votes took) and `same_email` (the accounts sharing an email with another voter that day). It prints account ids, never emails.
3. Check before voiding. Open the post (`GET /posts/{post_id}`): is it a post a group would push (a claim in the news that day, a post shared in one place)? A burst of new accounts on a post that many people saw at once can be real. Accounts that share an inbox are one person, whatever the post. Void only the accounts you would explain in the incident record; leave out an account you are unsure of.
4. See what voiding would do; nothing is written:

   ```bash
   python tools/void_accounts.py void <uid> [<uid> ...] --env config/prod.env
   ```

   It exits 1, writing nothing for any account, when one of them has no record; a deleted account is listed as `deleted` and skipped.
5. Void them:

   ```bash
   python tools/void_accounts.py void <uid> [<uid> ...] --env config/prod.env --yes
   ```

   Each account is disabled first (`disabled_at` on its record: from then on its votes are refused as `unauthorized`, even with a token that has not expired), then its votes are released one transaction each. On a post still open the vote leaves the totals and the score is blended again, the change going into today's votes entry; earlier entries do not change. On a post whose verdict is published the vote is left as it is: the score is the fact-check's, and if that verdict is ever corrected (section 6) the correction drops the vote itself. On a post a correction paused today (section 6) the vote is left too (`votes_left_paused`), so that the post keeps one votes entry for the day; run the same command again tomorrow and it releases those. The accounts keep their records and their `r` and `s`. A run that stops half-way is run again: it does only what is left.
6. Record the incident in `docs/incidents/` (section 5): the alert's lines, what you checked and why it convinced you, the accounts' ids (never their emails), the script's output, and the time.

The script writes through the store with your credentials, not through the API (as in section 6): the Data Access audit logs record the writes under your account, and maintenance mode does not hold it. Unlike deleting an account, voiding keeps the record and the votes on closed posts, and the account cannot vote again.

## 9. Removing an author's record or a pasted text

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

then the same with `--yes`. For a pasted text, `post <post_id>` (the `text:` id the report names) in place of `author <handle>`. The author's tombstone, `{handle, removed}`, is written first; then each post is erased in one transaction: its history entries become tombstones that keep their leaves in their days' trees, and its document and its votes are deleted. A post too large for one transaction (2E + V + 1 writes above 500: E history entries, V votes) is printed and not erased; the exit status is then 1. A run that stops half-way is run again: it writes the same tombstone and finds only the posts not yet erased.

The script writes through the store, not through the API, so maintenance mode (section 2), which holds the routes, does not hold it, and it needs none: each post is erased in one transaction, which a vote or a check of the same post either precedes or follows, and the author's tombstone is written before any post, so a check meanwhile already scores the author as removed.

Afterwards. Run the removal once more without `--yes`: it must report 0 posts. A check of one of the author's posts that was running during the removal can leave that post behind, and the same command with `--yes` erases it. Then run the outsider's check (`tools/verify_audit.py`) on any other post, with `--contract` the contract in use, `--from-block` its deployment block (`docs/chain/README.md`) and `--day` a finished day on which an erased post had an entry: every step passes, and step 4 prints how many of the day's entries are erased. The removed posts answer 404; a later check of one of them starts again as a new post, with a new pseudonym and history, and scores the author as removed. The events already on the chain stay; with the post's document gone and its entries tombstones, nothing in the database ties them to the post (4.1.8.5). The removal is complete once the backups' and PITR's retention has passed (4.2.5). Record the request and the run in `docs/incidents/` (section 5), without the handle, the text or a link; the author may then delete the proof post.

## 10. Restoring the database

4.2.5, C.8. When data is lost or corrupted and a point repair (section 11) cannot mend it: many documents, an error whose minute is not known, a post whose history has moved on since, or a whole collection gone. A restore always takes the whole database to one moment, never one collection: a post and its history are written by the same transaction (I1). It writes a new database; the old one is kept, as it is, and never deleted by the restore. Firestore's free allowance is one database's, the first one made in the project; when that one is deleted, the next database created gets it (Google's page on Firestore's quotas, read on 30 November 2026): from the restore on, the service's reads and writes go to the new database and are billed from the first one, and deleting the old database later does not move the allowance to the restored one. The monthly budget of section 1 is what watches that cost; the Firestore alert of section 1 counts each database apart (it reads the per-database metrics), so it goes on with the new database.

Two sources. A daily backup, kept 14 days, loses everything since it was taken: at most a day. Point-in-time recovery, the database as it was at a whole minute of the last 7 days, loses at most the minute before the error. Prefer the minute when the error's time is known. The minute cannot be earlier than the database's earliest version (`gcloud firestore databases describe --database=<FIRESTORE_DATABASE>` shows `earliestVersionTime`): a database that was itself restored keeps no minute from before its restore, and earlier minutes are in the database it replaced.

What users see meanwhile: maintenance mode, every route 503 with `Retry-After: 300` and the panel's "busy", from step 1 until the merge of step 8. Checks, votes and reports are refused, not queued.

1. Maintenance on (section 2):

   ```bash
   infra/maintenance.sh on
   ```

   From now until the pull request of step 8 is merged, merge nothing else to main, Dependabot's pull requests included: `config/prod.env` keeps `MAINTENANCE_MODE=false` (step 3), so any merge deploys it and reopens the routes on the old database. If one is merged anyway, run `infra/maintenance.sh on` again before going on, and write the window in the incident record: what was written to the old database in it is not in the restored one.
2. Sign in with your own account (`gcloud auth login`; for the tool of step 6 also `gcloud auth application-default login`, as in section 6, step 2). Choose the source and a new database id (4 to 63 lowercase letters, digits and hyphens, starting with a letter, ending with a letter or a digit, and not shaped like a UUID, such as `restored-20261201`; never the id in use):

   ```bash
   infra/restore.sh backups
   infra/restore.sh from-backup <backup> <new database id>
   infra/restore.sh to-minute <YYYY-MM-DDTHH:MM, UTC> <new database id>
   ```

   The script refuses the database in use and an id Firestore would not take before it asks anything, and then refuses unless the revision that serves each of the two services is in maintenance (a maintenance revision that failed to start does not count). It waits for the restore, asking every 30 s for at most an hour, and then prints the steps below with their values. It changes nothing else: both services still use the old database.
3. On a branch, in `config/prod.env`: `FIRESTORE_DATABASE=<new database id>`. Leave `MAINTENANCE_MODE=false` in the file: CD's smoke test refuses a revision in maintenance (its `/audit` answers 503), and the merge of step 8 is what reopens the routes.
4. The new database's point-in-time recovery and daily backup schedule, which a restore does not carry over, with that file:

   ```bash
   infra/01-project.sh
   ```

5. A new contract. The restored database is older than the chain: its history numbers go back, so what it records from now on would not continue what the old contract holds (4.2.5.4). Verification does not join the two contracts: the old contract's events stay valid for the days they cover, and each contract is checked on its own (`docs/chain/README.md`, "After a restore or a new signing key"). The RPC URL and the signing key are pasted, neither shown nor kept in the shell's history:

   ```bash
   read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL
   read -rs CHAIN_PRIVATE_KEY && export CHAIN_PRIVATE_KEY
   python chain/deploy.py
   unset CHAIN_PRIVATE_KEY CHAIN_RPC_URL
   ```

   In the same `config/prod.env`, `CHAIN_CONTRACT_ADDRESS` and `CHAIN_FIRST_BLOCK` together: its address, and the deployment block it prints. The nightly audit check reads the contract in use from that block. The block goes into the table of step 7 too. The new contract's source is then verified on the explorer; `docs/chain/README.md`, "Deploying a contract", says how (step 4) and what to do if the script ends with an error (step 2).
6. The lost entries: the `ScoreRecorded` events of the old contract whose entry the restored database does not hold. Their scores and vote totals can be read back from the events; who voted cannot. `--since` is the Malaysian day of the backup, or of the minute, restored to; `--from-block` is the old contract's deployment block, from the table of contracts in `docs/chain/README.md`; the tool reads the chain with no key, through the RPC node the service uses, and writes nothing (`docs/chain/README.md`, "After a restore or a new signing key"):

   ```bash
   read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL
   python tools/lost_entries.py --env config/prod.env --contract <the old contract> --from-block <its deployment block> --since <YYYY-MM-DD>
   ```

   It prints each lost entry, then the days whose roots the new contract will hold instead, each compared with that day's anchor alone. This first list can hold more than the restore lost: an entry the backup holds open, and a day the restored database has no anchor of, are listed until the daily job closes the one and anchors the other. Then an entry that took no vote after the backup closes to the hash the old contract holds, and a day whose leaves the restore did not change gets the old contract's root, and both drop out. Step 10 runs the tool again for the final list. Against the old contract, only the days on that final list fail step 4 of the check, since its roots of them count what the restore lost; a day the restore did not change has the same root on both contracts.
7. The contracts' table in `docs/chain/README.md`: a row for the new contract, with its deployment block, "in use" as its last day and "database restore" as the reason, and the old row "replaced on" today. Its first day, and the old row's last day, come with step 11. The root `README.md`'s link to the contract and its check command name the new contract and its block.
8. The pull request with the changes of steps 3, 5 and 7, in `config/prod.env`, `docs/chain/README.md` and `README.md` (`tests/deploy/test_contract_in_use.py` fails until the three agree). Its merge deploys, in CD's step 4, the rules, the indexes and the TTL policies to the new database (a backup holds no TTL policy and no security rules, C.8), then revisions of both services that use the new database and the new contract; once the smoke test passes they take the traffic and the routes reopen.
9. Maintenance off: the three jobs resume.

   ```bash
   infra/maintenance.sh off
   ```

10. Once the daily job has recorded a day's root on the new contract (at 00:10, the first night after the routes reopened), the command of step 6 again: the daily job has now closed what the backup held open and anchored every day since the backup, so this list is the final one, of what the restore lost and of the days whose root on the old contract is superseded. Then each contract checked on its own (4.2.5.4), a run each from its own deployment block, on one post: the new contract for yesterday, the old one for a day before the backup, whose root the restored database holds as the old contract does. What a run finds recorded on the other contract it prints as recorded there, with that contract's address, and it fails nothing:

    ```bash
    python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> --contract <the new contract> --from-block <its deployment block> https://x.com/<user>/status/<id>
    python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> --contract <the old contract> --from-block <its deployment block> https://x.com/<user>/status/<id> --day <a day before the backup>
    ```

11. The incident record (section 5): the cause, the source and the moment restored to, the new database's id, the old and the new contract, the lost entries and the superseded days of step 10's final list, the checks of step 10, and the times of steps 1 and 8. Its pull request also completes the table of contracts in `docs/chain/README.md`: the new contract's first day, the day of its first `DayRecorded` event, and the old contract's last day, the day before it, in place of "replaced on".

What comes back with the restore, and is done again: anything erased after the restore moment. An author's record or a pasted text removed since (section 9) and accounts voided since (section 8) are in the incident records: run them again. An account deleted since (`DELETE /me`) is gone from Firebase Authentication, but its record and votes are back in the restored database, and no tool here finds them: write it in the incident record as open, with the restore moment.

The old database is deleted only once the restore is checked, by hand (`docs/decommissioning.md` names every database to delete at the end).

## 11. Repairing documents from point-in-time recovery

4.2.5: for the system's own errors, such as a job that wrote a wrong field into some posts at a known time. The documents are read as they were at the whole minute before the error and written back. The minute is one that point-in-time recovery still keeps: within the last 7 days and not before the database's earliest version, which after a restore is the restore itself (`gcloud firestore databases describe --database=<FIRESTORE_DATABASE>` shows `earliestVersionTime`; earlier minutes are in the database the restore replaced). The rest of the database is not touched, and no maintenance mode is needed: the writes of a call are one transaction, which writes only while every document still is the version the script read, so a vote or a check that arrives in between is never overwritten.

1. Sign in with your own account and set the project, as in section 6, step 2.
2. Find the minute before the error (from the logs, section 1) and the documents, each as `<collection>/<id>` (`posts/x:1845000000000000000`, `history/x:1845000000000000000__3`, `checks/<check id>`). See what differs; nothing is written:

   ```bash
   python tools/repair_from_pitr.py <collection>/<id> [<collection>/<id> ...] --at <YYYY-MM-DDTHH:MM, UTC> --env config/prod.env
   ```

   It prints, for each document, the fields that differ between that minute and now, with both values; for `users` only the fields' names, never their values.
3. Write them back:

   ```bash
   python tools/repair_from_pitr.py <collection>/<id> [<collection>/<id> ...] --at <YYYY-MM-DDTHH:MM, UTC> --env config/prod.env --yes
   ```

   All the documents of a call are written, or none: when one changed after the script read it, the script names it, writes nothing and ends with status 1; run step 2 again. One call takes at most 100 documents.

What it refuses, for the whole call and before any write (exit 1):

- a collection the store does not have, and more than 100 documents;
- a minute that is not whole, is in the future, or is older than 7 days (point-in-time recovery keeps one version a minute for 7 days), and a minute the database cannot be read at, which is what a minute from before its earliest version gives;
- a document that did not exist at that minute: the script writes documents back and never deletes one;
- a document that does not exist now: an erasure (section 9), an account's deletion (`DELETE /me`) or the TTL removed it after that minute, and writing it back would undo that;
- a `users` document that is now the tombstone of a deleted account, and an `authors` document that is now the mark of a removed author (section 9): neither record is ever written again;
- a post (`posts` or `history`) erased and checked again since that minute: the check made a new document with a new pseudonym, even one that ended without a result, and an erasure is never undone, so the erased post's old pseudonym is never written back under its post ID (4.1.8.5);
- a post (`posts` or `history`) whose history has an entry written after that minute, including the day's votes entry, whose time moves with each vote (table 4.7). Writing the post back alone would leave a score that is not its last entry's (I1) and a hash chain that no longer continues (I6);
- a `history` entry that was closed or recorded on the chain after that minute, and a `day_anchors` document whose root was sent or recorded after it: written back, either would be sent to the chain a second time (I4).

For the last two, restore the whole database to that minute instead (section 10).

What it does not check, and you do: a vote written back alone does not change its post's totals.

The writes are in the Data Access audit logs under your account (C.2). Record the incident (section 5): the error, the minute, the documents, the preview's output, and the time.
