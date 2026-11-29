# Deploying CrowdTrust: from the repository to Cloud Run, Firebase Hosting and the Chrome Web Store

System design 4.1.9 and figure 4.15. One production environment in one Google Cloud project (C-4); every merge to `main` deploys; nothing in the repository, in CI or on a laptop is a key (NFR-SC-2). This page is the one-time setup by an owner of the project, then what happens on each merge and how to operate it. The runbook is `docs/runbook.md`, the end of the project `docs/decommissioning.md`.

## The shape

| | Where | Made by |
|---|---|---|
| Settings that are not secrets | `config/prod.env`, one file, every key listed | pull requests |
| The four secrets (4.1.7): the posts' HMAC key, the Sepolia signing key, the RPC URL, the fact-check API key | Secret Manager, injected into each service's revision as environment variables: the public service gets the HMAC key and the fact-check key, the internal one all four | an admin, by hand, once |
| The web API key (public, but rejected by the hygiene check) | the GitHub Actions secret `VITE_FIREBASE_API_KEY` | an admin, once |
| Once-only resources: APIs, image repository, database, bucket, service accounts, secrets' containers, GitHub's identity, scheduler jobs | the Google Cloud project | `infra/` scripts, run again when something changes |
| The backend's image, the database's rules, indexes and TTL, a revision of each of the two Cloud Run services, the website, the extension package | built and deployed by `.github/workflows/cd.yml` | every merge to `main` |
| The contract on Sepolia | `chain/deploy.py` (`docs/chain/README.md`) | an admin, once |
| The extension in the Chrome Web Store | the package CD builds, uploaded by a person (each update is reviewed) | the Extension and Backend Lead |

One image runs as two Cloud Run services (figure 4.2, C.2), so that the signing key never sits in the process that faces the internet (4.1.7):

| | `crowdtrust-api` | `crowdtrust-jobs` |
|---|---|---|
| `SERVICE_ROLE` | `public`: the public routes; `/internal/*` answers 404 | `internal`: the three routes Cloud Scheduler calls; every other path answers 404 |
| Reached by | the internet (`--ingress all`, unauthenticated calls allowed) | Cloud Scheduler only (`--ingress internal`, no unauthenticated calls; `crowdtrust-scheduler` holds Cloud Run Invoker on it, and the application checks its OIDC token again) |
| Service account and roles | `crowdtrust-api`: Firestore, Firebase Authentication admin (DELETE /me), logs | `crowdtrust-jobs`: Firestore, logs |
| Secrets | `audit-hmac-key`, `factcheck-api-key` | all four |
| Cloud Run (C.4) | request timeout 60 s, at most 3 instances, concurrency 8, minimum `CLOUD_RUN_MIN_INSTANCES` | request timeout 15 min (the scheduler's attempt deadline), 1 instance, concurrency 3, minimum 0 |

Both: 1 vCPU and 2 GiB, request-based billing, a startup probe on `GET /health`. `/health` answers on both services.

CD, seven steps: the model manifest is read and the weights downloaded and checked against their SHA-256; the image is built, tagged with the commit and pushed to Artifact Registry, and its vulnerability scan by Artifact Analysis is awaited (at most 15 minutes): a HIGH or CRITICAL finding, or no finished scan, stops the deployment before anything is deployed (4.3, appendix D); the database's rules, indexes and TTL policy (on `expires_at` in `checks`, `reports`, `factcheck_cache`, `rate_limits` and `users`, where only the tombstone of a deleted account has the field) are deployed from the files in the repository; each of the two services gets a revision with no traffic, the public one is smoke-tested at a tagged address (`tools/smoke.py`), the internal one, which the runner cannot reach, passes its startup probe or the deployment stops, and only then do both get all traffic; the website is built and published to Firebase Hosting; the extension is built with its fixed key and packaged. GitHub Actions gets short-lived credentials through workload identity federation. While `GCP_PROJECT_ID` in `config/prod.env` is empty the workflow does nothing, so the repository works without a project.

## Once per project

Needs: an owner of the Google Cloud project with the `gcloud` CLI signed in (`gcloud auth login`), Python 3.12, Node 22, Bash (Git Bash on Windows).

1. **The project.** Create it in the Firebase console (that makes the Google Cloud project with Hosting and Authentication available), with the default resource location `asia-southeast1`, and link billing. Set up sign-in as `docs/setup/firebase.md` says; its steps 1 and 3 give the web app's config and the extension's fixed key, which the file below needs.
2. **`config/prod.env`.** Put in `GCP_PROJECT_ID` and `GCP_PROJECT_NUMBER` (Project settings in either console). Every other key can wait; `python infra/config.py check` says whether the file is well formed, and CI runs it on every pull request.
3. **The resources.** From the repository root:

   ```bash
   infra/01-project.sh
   ```

   APIs; the Artifact Registry repository `crowdtrust` with a cleanup policy that keeps the five newest images; the Firestore database in native mode with daily backups kept 14 days and point-in-time recovery (4.2.5); the bucket of the model weights when `MODEL_BUCKET` is set; the log bucket `crowdtrust-logs` in `GCP_REGION`, kept 30 days, and the `_Default` sink pointed at it, before anything is deployed, so the request logs with their client addresses are kept in Singapore and never in the global default bucket (4.1.7, C.2); the service accounts `crowdtrust-api` (the public service: Firestore, account deletion, logs), `crowdtrust-jobs` (the internal service: Firestore, logs), `crowdtrust-scheduler` (Cloud Scheduler's tokens), `crowdtrust-deploy` (CD, which also reads the image's scan result) and `crowdtrust-preview` (Hosting previews), each with only its roles; and the Data Access audit logs of Firestore and Secret Manager (C.2), so that what an administrator reads or writes under a personal account is recorded. The two services' own Firestore reads and writes are exempted: they are the services' normal work and are in the application's log. The script turns on the Container Scanning API too, so every image pushed is scanned.

   **People's roles** (C.2), by hand, since the members' addresses are not in the repository: the project's administrative role (Owner) only for the Extension and Backend Lead and the Coordinator and Test Lead, who run the administrative operations with their personal accounts; the other members Viewer, which reads but changes nothing. Reading the Data Access audit logs needs Private Logs Viewer (`roles/logging.privateLogViewer`), which the two administrators have as owners.
4. **The secrets' containers.**

   ```bash
   infra/02-secrets.sh
   ```

   Each secret is readable by the service that needs it: the public service's account `audit-hmac-key` and `factcheck-api-key`, the internal one's all four. A project where an earlier version of the script gave the public account all four loses that account's access to `chain-private-key` and `chain-rpc-url` on the next run. Then add the values from a shell, never through the repository. The HMAC key is needed before the first deployment (neither service starts on Firestore without it); the other three can come later (without an RPC URL nothing is sent to the chain, and CD binds a secret only once it has a version):

   ```bash
   python -c "import secrets; print(secrets.token_hex(32))" | gcloud secrets versions add audit-hmac-key --data-file=- --project <project id>
   ```

5. **GitHub's identity.**

   ```bash
   infra/03-github.sh
   ```

   It prints `GCP_WORKLOAD_IDENTITY_PROVIDER=…`: put that line in `config/prod.env`. A workflow on `main` may act as `crowdtrust-deploy`; one on a pull request only as `crowdtrust-preview`; a fork has no identity at all. In the GitHub repository, add the Actions secret `VITE_FIREBASE_API_KEY` (the web API key from the Firebase web app's config).
6. **The rest of `config/prod.env`.** `python infra/config.py env` prints the public service's URL (`SERVICE_URL`, Cloud Run's deterministic address): it is `VITE_API_BASE_URL`. `JOBS_SERVICE_URL`, the internal service's, is what the scheduler calls; nothing else needs it. `VITE_WEB_BASE_URL` is `https://<project id>.web.app`; `CROWDTRUST_ALLOWED_ORIGINS` is that, `https://<project id>.firebaseapp.com` and `chrome-extension://<extension id>`; the `VITE_FIREBASE_*`, `VITE_GOOGLE_OAUTH_CLIENT_ID` and `VITE_EXTENSION_PUBLIC_KEY` values come from `docs/setup/firebase.md`. Open the pull request; CI checks the file.
7. **The first deployment.** Merge; the CD workflow runs and creates both services. `gcloud run deploy` refuses `--no-traffic` when it creates a service, since there is no earlier revision to keep the traffic on, so CD first asks whether each service exists: one that does not gets its first revision with all traffic and without the smoke tag, and the public one is smoke-tested at its own address. No client calls either before the test: the website is published after this job, and the scheduler's jobs come with step 8. The run's summary names both services' revisions and the website. Later deployments keep the traffic on the old revisions until the public smoke test passes and both new revisions started; the smoke test fails the deployment if the public revision does not start, cannot reach Firestore, has the wrong origins or answers an internal route.
8. **The scheduler.**

   ```bash
   infra/04-scheduler.sh
   ```

   After the first deployment, since it needs `crowdtrust-jobs` (it stops with a message, changing nothing, while the service is not there). It grants `crowdtrust-scheduler` Cloud Run Invoker on `crowdtrust-jobs` and makes the three jobs of `config/prod.env`'s schedules, calling the internal service's routes with OIDC tokens for its URL (NFR-SC-5), with an attempt deadline equal to its request timeout; run it again whenever a schedule changes.
9. **The accounts of the tests** (4.3.5). With Email/Password sign-in on (`docs/setup/firebase.md`), `firebase-admin` installed (`pip install -r backend/requirements.txt`) and `gcloud auth application-default login` done:

   ```bash
   infra/05-test-accounts.sh accounts <email of the verified one> <email of the unverified one>
   infra/05-test-accounts.sh participant <email> <number>
   ```

   The first makes the two test accounts, one with its email marked verified and one without; the second makes a participant's account of the user test when it is missing (the participant verifies the address as anyone who signs up does) and sets its custom claim `participant` to the number, which the backend reads from the token. The addresses are given on the command line and never kept in the repository. A new account's password is printed once and stored nowhere: hand it over privately. An account that exists is left as it is, apart from the participant number.
10. **Sepolia** (when the chain goes live): `docs/chain/README.md`. The signing key and the RPC URL go into Secret Manager as `chain-private-key` and `chain-rpc-url`, the contract's address into `config/prod.env`, and the next merge deploys a revision that sends.
11. **The extension.** Download `crowdtrust-extension-<commit>.zip` from the CD run and upload it to the Chrome Web Store (unlisted; the same key as `docs/setup/firebase.md`, step 3, keeps the ID). Each update is reviewed; the panel's fall-back is to load the unpacked `extension/dist` (R12).

## Every merge to main

`.github/workflows/cd.yml`, about ten minutes. Each revision's environment is exactly the service's section of `config/prod.env` plus the project and its `SERVICE_ROLE`, and for the internal service the scheduler's audience and account (`python infra/config.py runtime-yaml public` and `… internal` print them); the image is tagged with the commit, and the settings are those of 4.1.9 and C.4: 1 vCPU and 2 GiB, CPU only while a request is handled (request-based billing: no work is left for after a response, 4.2.3), startup CPU boost, a startup probe on `GET /health` every 5 s for up to 2 minutes; for the public service concurrency 8, a 60-second request timeout, at most 3 instances and the minimum of `CLOUD_RUN_MIN_INSTANCES` (1 during user testing, NFR-PF-5); for the internal one concurrency 3, a 15-minute request timeout (a daily task may run minutes), one instance at most and none when idle. Each revision is named after the commit, so the Cloud Run revision history and the Git history say what ran when.

The database step only adds (4.1.9): it runs before the traffic moves and is not rolled back with it, so it creates new indexes and deploys the rules, and never deletes an index or a field setting that the file no longer has (the deploy runs without `--force`). An index that a release stopped using is deleted by hand, in a later release, once the revision that used it no longer serves:

```bash
gcloud firestore indexes composite list --project <project id>
gcloud firestore indexes composite delete <index id> --project <project id>
```

Pull requests get a website preview: a Firebase Hosting channel that lasts seven days, its address in the `website preview` job's summary. The `image` job of CI builds the container and runs the smoke test against it in memory mode on every pull request, so a broken Dockerfile never reaches `main`.

## Operating

- **Rollback**: traffic back to the previous revision of both services; the commit each ran is in its name.

  ```bash
  gcloud run services update-traffic crowdtrust-api --region asia-southeast1 --to-revisions <revision>=100
  gcloud run services update-traffic crowdtrust-jobs --region asia-southeast1 --to-revisions <revision>=100
  ```

- **Maintenance mode** (4.2.5): every public and internal route answers 503 with `Retry-After: 300`, on both services, and the three scheduler jobs are paused; the panel shows "busy" and `/health` goes on. Immediately, without a build:

  ```bash
  infra/maintenance.sh on
  ```

  `infra/maintenance.sh off` ends it. The next merge deploys the file's value again, so set `MAINTENANCE_MODE` in `config/prod.env` too when the mode must outlast it, and back to `false` after (`docs/runbook.md`, section 2).
- **Logs**: Cloud Logging, `resource.type="cloud_run_revision"`, in the bucket `crowdtrust-logs` in `asia-southeast1`, kept 30 days and not extended (4.1.7, NFR-PR-2); the `_Default` sink writes every log there but the Admin Activity and System Event audit logs, which Google keeps in `_Required`. In Logs Explorer, refine the scope to that bucket. Every line the service writes is a JSON object (`jsonPayload`): a request line with `path`, `status` and `ms`, or an event with `event` (`degraded_check`, `external_failure`, `chain_balance_low`, …); no IP, email or post text (4.1.7). `LOG_LEVEL` in `config/prod.env` sets the level.
- **A model release** (UC-11): the Machine Score Lead uploads the weights to the bucket under a version prefix and opens a pull request that changes `ml/MODEL_MANIFEST.json` (`.github/scripts/fetch_models.py` describes it: version, bucket, each file's path and SHA-256). CD downloads the files, stops on a wrong hash, bakes them into the image, and the revision reports the version in `/health` and in every score's `model_version`.
- **Changing a setting**: a pull request on `config/prod.env`; the merge deploys a revision with it. Secrets: a new version in Secret Manager, then any deployment (`docs/runbook.md`).
- **Backups** (4.2.5): daily, kept 14 days, and point-in-time recovery for 7 days; restoring writes a new database, after which CD's fourth step redeploys the rules, indexes and TTL.
- **Rate limits** (4.1.7, C.2): the seven numbers are keys of `config/prod.env` (`CHECKS_PER_MINUTE`, `CHECKS_PER_DAY`, `VOTES_PER_MINUTE`, `VOTES_PER_DAY`, `REPORTS_PER_MINUTE`, `REPORTS_PER_DAY`, `FEEDBACK_PER_MINUTE`); the user test shares one address, so they are changed there, without a code change, and the next deployment applies them. The counts live in the `rate_limits` collection, so every instance of the revision shares them.

## Not automated

Budget alerts, the uptime check and the alerting policies of table 4.10 are created in the console during the user-testing milestone; the people's roles of C.2 and the Chrome Web Store listing are made by hand.
