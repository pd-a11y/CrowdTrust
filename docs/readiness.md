# The readiness list of the user test

System design 4.3.5 (appendix D.5): the user test does not start until every item below is met. It is the third gate of figure 4.14. Two people confirm each item, and write their names and the day in the last column; an item a script checks is still confirmed by two people, who read the script's line.

`tools/readiness.py` checks the items a machine can read (the column "Script"). It prints each as `ok` or `NOT READY` with the reason, and its exit status is 0 only when all are ok:

```bash
python tools/readiness.py --billing-account <billing account id>
```

Run it from the repository root, on a checkout of `main` that is up to date (the freeze and the minimum of instances are read from the checkout's `config/prod.env`), in the developer environment (it reads `ci.yml` with PyYAML), signed in to GitHub with `gh` as an administrator of the repository (only an administrator can read the branch protection) and to Google Cloud with `gcloud` as an owner of the project who can see the billing account. It changes nothing: every command it runs gets, lists, describes or views, and it refuses any other before running it.

## The fourteen items (4.3.5)

| # | Item | What shows it | Script | Confirmed by (two people, day) |
|---|---|---|---|---|
| 1 | The performance measurement of milestone 010 meets the three performance criteria of table 4.12. | The measurement's report (`tests/perf/`). | no | |
| 2 | The security tests all pass on the tagged revision. | The security tests' run on the revision at the smoke tag. | no | |
| 3 | The failure drill is done, and every alert was delivered. | The drill's record (`docs/drills.md`, "The failure drill"): each alert of `docs/runbook.md`, section 1, raised once and received on the email channels and the console's mobile app. | partly: every alert policy `infra/monitoring.py` names exists once and is on, the two of the user test (availability, `rate_limited`) among them | |
| 4 | The daily backups and point-in-time recovery are on, and a restore was rehearsed once on a temporary database, with the scheduler's jobs paused in maintenance mode, a new contract deployed and the old one checked on its own (C.8). | The rehearsal's record (`docs/drills.md`, "The restore drill"); `docs/chain/README.md`, "After a restore or a new signing key". | partly: point-in-time recovery is on and a daily backup schedule exists, on the database `FIRESTORE_DATABASE` names | |
| 5 | The heuristic review and the accessibility checklist are closed. | Their issues, all closed. | no | |
| 6 | The extension passed the Chrome Web Store's review, or the fall-back (developer mode) is ready (R12). | The store's listing, or the unpacked package and its instructions. | no | |
| 7 | The privacy notice and the test accounts are checked. | The notice's version (`PRIVACY_NOTICE_VERSION`) against its text; the two accounts of `infra/05-test-accounts.sh`. | no | |
| 8 | The runbook and the on-call rota are confirmed. | `docs/runbook.md`, section 1 (the answering hours of C.8 and the two receivers by role), and the rota with the names and hours, kept outside the repository; the two open points of section 7, a personal-data breach, settled. | no | |
| 9 | The budget's reminder is set (R6). | The budget of `infra/06-monitoring.sh budget`. | yes: a budget named `CrowdTrust: monthly cost` that names this project exists on the billing account | |
| 10 | The nightly audit check passed seven nights in a row. | The runs of the workflow "Nightly audit check" (`.github/workflows/audit-nightly.yml`). | yes: on each of the last seven Malaysian nights a scheduled run succeeded and its check step ran (tonight counts once its run has started). A night on which a value the check needs was empty ends green having checked nothing, and does not count | |
| 11 | The check rate on site is worked out: for each session the number of people P, the most checks c a person makes in a minute in the task script and the venue network's number of outgoing addresses are recorded; P × c is at most 30 a minute per address (3 each for 10 people, 1 each for 30); a session's checks stay under the daily limit D; the new posts of a day stay under the recheck's capacity (about 80); and a rehearsal with P devices ran on the venue's network. | The session plan's numbers and the rehearsal's record; the limits in `config/prod.env` (`CHECKS_PER_MINUTE`, `CHECKS_PER_DAY`). | no | |
| 12 | The ethics approval's number is recorded, and only after it is the `STUDY` switch turned on (C-8, R8). | The approval letter; the pull request that sets `STUDY=true`. | no | |
| 13 | The backend, the model manifest and the scoring parameters are frozen (4.1.9). | `FREEZE=true` in `config/prod.env`; from then on CI's freeze guard fails a pull request that changes `PARAMS_VERSION`, `CROWD_K`, `NEW_ACCOUNT_CAP` or `ml/MODEL_MANIFEST.json` (`.github/scripts/freeze_guard.py`). | yes: `FREEZE=true` | |
| 14 | The posts the task scripts use were checked beforehand, and cover the interface states the user test is to show. | The task scripts' list of posts, each with its state. | no | |

## The readiness checks of table 4.12

| Requirement | What is checked | Script | Confirmed by (two people, day) |
|---|---|---|---|
| NFR-MT-2 | The branch protection of `main` asks for at least one review and for CI's jobs, by the names `ci.yml` gives them, as required checks. A job a change does not need reports itself skipped, which GitHub counts as passed. | yes | |
| NFR-PF-5 | The public service keeps one instance during the user test: `CLOUD_RUN_MIN_INSTANCES=1` in `config/prod.env` (or the next deployment would set it back) and in the running service. The other half of the criterion, no more starts than deployments plus one, is measured during the user test. | yes | |
| NFR-PR-2 | The TTL policy on `expires_at` is active on every collection group CD's database step sets one on (`checks`, `reports`, `factcheck_cache`, `rate_limits`, `users`). | yes | |
| NFR-SC-2 | Each of the two services takes its secrets from Secret Manager, the secrets 4.1.7 gives it and no other, and holds none as a plain variable. | yes | |

## What the script reads, and what is still to confirm

Nothing here has run against the real project or the real repository: there was none when the script was written, and its tests answer for `gh` and `gcloud` from recorded answers. On the first real run, a `NOT READY` whose reason names a missing field may be the script's mistake rather than the project's; compare it with the console and correct the script.

| Command | Checked against the vendor's reference pages | Still to confirm |
|---|---|---|
| `gcloud monitoring policies list --project=P --format=json` | yes | the output's `displayName` and `enabled` (the REST AlertPolicy's fields) |
| `gcloud billing budgets list --billing-account=A --format=json` | yes | the output's `displayName` and `budgetFilter.projects`: the list page does not document its fields, and the Budget API's reference gives the form `projects/{project}` without saying whether that is the project's number or its id, so the script takes either |
| `gcloud projects describe P --format=json` | no: the form `infra/lib.sh` uses | the output's `projectNumber`; asked only while `GCP_PROJECT_NUMBER` is empty in `config/prod.env` |
| `gcloud firestore backups schedules list --database=D --project=P --format=json` | yes | the output's `dailyRecurrence` (the REST BackupSchedule's field) |
| `gcloud firestore fields ttls list --collection-group=G --database=D --project=P --format=json` | yes | the output's `name` and `ttlConfig.state` (CD reads the same state) |
| `gcloud firestore databases describe --database=D --project=P --format=json` | no: the form `infra/01-project.sh` uses, not on the pages read | the output's `pointInTimeRecoveryEnablement` (the REST Database's field) |
| `gcloud run services describe S --region=R --project=P --format=json` | no: the form CD uses | the minimum of instances as the annotation `autoscaling.knative.dev/minScale`, and the secrets as `env[].valueFrom.secretKeyRef` |
| `gh api repos/OWNER/REPO/branches/main/protection` | no: GitHub's REST API, outside the pages read | `required_pull_request_reviews.required_approving_review_count`, and `required_status_checks.contexts` or `.checks[].context` |
| `gh run list --repo=R --workflow=audit-nightly.yml --event=schedule --limit=30 --json=conclusion,createdAt,databaseId` | yes: GitHub's CLI manual gives the four flags and the three fields | the values of `conclusion` (`success` for a run that passed) |
| `gh run view RUN --repo=R --json=jobs` | partly: GitHub's CLI manual gives the field `jobs`, and does not show what a job holds | each job's `steps`, with a step's `name` and `conclusion` (`success`, or `skipped` when the check did not run) |

Item 10 counts scheduled runs only. GitHub may delay a scheduled run when its runners are busy, and may drop it; a night without a scheduled run is a missing night, a run started by hand does not replace it, and the seven nights then start again. In a public repository GitHub also switches scheduled workflows off after 60 days without activity in the repository.
