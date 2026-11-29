# Deploying CrowdTrust: from the repository to Cloud Run, Firebase Hosting and the Chrome Web Store

System design 4.1.9 and figure 4.15. One production environment in one Google Cloud project (C-4); every merge to `main` deploys; nothing in the repository, in CI or on a laptop is a key (NFR-SC-2). This page is the one-time setup by an owner of the project, then what happens on each merge and how to operate it. The runbook is `docs/runbook.md`, the end of the project `docs/decommissioning.md`.

## The shape

| | Where | Made by |
|---|---|---|
| Settings that are not secrets | `config/prod.env`, one file, every key listed | pull requests |
| The four secrets (4.1.7): the posts' HMAC key, the Sepolia signing key, the RPC URL, the fact-check API key | Secret Manager, injected into the revision as environment variables | an admin, by hand, once |
| The web API key (public, but rejected by the hygiene check) | the GitHub Actions secret `VITE_FIREBASE_API_KEY` | an admin, once |
| Once-only resources: APIs, image repository, database, bucket, service accounts, secrets' containers, GitHub's identity, scheduler jobs | the Google Cloud project | `infra/` scripts, run again when something changes |
| The backend's image, the database's rules, indexes and TTL, the Cloud Run revision, the website, the extension package | built and deployed by `.github/workflows/cd.yml` | every merge to `main` |
| The contract on Sepolia | `chain/deploy.py` (`docs/chain/README.md`) | an admin, once |
| The extension in the Chrome Web Store | the package CD builds, uploaded by a person (each update is reviewed) | the Extension and Backend Lead |

CD, seven steps: the model manifest is read and the weights downloaded and checked against their SHA-256; the image is built, tagged with the commit and pushed to Artifact Registry; the database's rules, indexes and TTL policy (on `expires_at` in `checks`, `reports`, `factcheck_cache` and `rate_limits`) are deployed from the files in the repository; a Cloud Run revision is deployed with no traffic, smoke-tested at a tagged address (`tools/smoke.py`) and then given all traffic; the website is built and published to Firebase Hosting; the extension is built with its fixed key and packaged. GitHub Actions gets short-lived credentials through workload identity federation. While `GCP_PROJECT_ID` in `config/prod.env` is empty the workflow does nothing, so the repository works without a project.

## Once per project

Needs: an owner of the Google Cloud project with the `gcloud` CLI signed in (`gcloud auth login`), Python 3.12, Node 22, Bash (Git Bash on Windows).

1. **The project.** Create it in the Firebase console (that makes the Google Cloud project with Hosting and Authentication available), with the default resource location `asia-southeast1`, and link billing. Set up sign-in as `docs/setup/firebase.md` says; its steps 1 and 3 give the web app's config and the extension's fixed key, which the file below needs.
2. **`config/prod.env`.** Put in `GCP_PROJECT_ID` and `GCP_PROJECT_NUMBER` (Project settings in either console). Every other key can wait; `python infra/config.py check` says whether the file is well formed, and CI runs it on every pull request.
3. **The resources.** From the repository root:

   ```bash
   infra/01-project.sh
   ```

   APIs; the Artifact Registry repository `crowdtrust` with a cleanup policy that keeps the five newest images; the Firestore database in native mode with daily backups kept 14 days and point-in-time recovery (4.2.5); the bucket of the model weights when `MODEL_BUCKET` is set; the service accounts `crowdtrust-api` (the service: Firestore, the four secrets, account deletion, logs), `crowdtrust-scheduler` (Cloud Scheduler's tokens), `crowdtrust-deploy` (CD) and `crowdtrust-preview` (Hosting previews), each with only its roles.
4. **The secrets' containers.**

   ```bash
   infra/02-secrets.sh
   ```

   Then add the values from a shell, never through the repository. The HMAC key is needed before the first deployment; the other three can come later (without an RPC URL nothing is sent to the chain, and CD binds a secret only once it has a version):

   ```bash
   python -c "import secrets; print(secrets.token_hex(32))" | gcloud secrets versions add audit-hmac-key --data-file=- --project <project id>
   ```

5. **GitHub's identity.**

   ```bash
   infra/03-github.sh
   ```

   It prints `GCP_WORKLOAD_IDENTITY_PROVIDER=…`: put that line in `config/prod.env`. A workflow on `main` may act as `crowdtrust-deploy`; one on a pull request only as `crowdtrust-preview`; a fork has no identity at all. In the GitHub repository, add the Actions secret `VITE_FIREBASE_API_KEY` (the web API key from the Firebase web app's config).
6. **The rest of `config/prod.env`.** `python infra/config.py env` prints the service's URL (`SERVICE_URL`, Cloud Run's deterministic address): it is `VITE_API_BASE_URL`. `VITE_WEB_BASE_URL` is `https://<project id>.web.app`; `CROWDTRUST_ALLOWED_ORIGINS` is that, `https://<project id>.firebaseapp.com` and `chrome-extension://<extension id>`; the `VITE_FIREBASE_*`, `VITE_GOOGLE_OAUTH_CLIENT_ID` and `VITE_EXTENSION_PUBLIC_KEY` values come from `docs/setup/firebase.md`. Open the pull request; CI checks the file.
7. **The first deployment.** Merge; the CD workflow runs. The run's summary names the revision and the website. The smoke test fails the deployment, with the traffic untouched, if the revision does not start, cannot reach Firestore or has the wrong origins.
8. **The scheduler.**

   ```bash
   infra/04-scheduler.sh
   ```

   The three jobs of `config/prod.env`'s schedules, calling the internal routes with OIDC tokens for the service's URL (NFR-SC-5); run it again whenever a schedule changes.
9. **Sepolia** (when the chain goes live): `docs/chain/README.md`. The signing key and the RPC URL go into Secret Manager as `chain-private-key` and `chain-rpc-url`, the contract's address into `config/prod.env`, and the next merge deploys a revision that sends.
10. **The extension.** Download `crowdtrust-extension-<commit>.zip` from the CD run and upload it to the Chrome Web Store (unlisted; the same key as `docs/setup/firebase.md`, step 3, keeps the ID). Each update is reviewed; the panel's fall-back is to load the unpacked `extension/dist` (R12).

## Every merge to main

`.github/workflows/cd.yml`, about ten minutes. The revision's environment is exactly the service's section of `config/prod.env` plus the project and the scheduler's audience (`python infra/config.py runtime-yaml` prints it), its image is tagged with the commit, and its settings are those of 4.1.9: 1 vCPU and 2 GiB, concurrency 8, request timeout 15 minutes (the daily task may run minutes), CPU only while a request is handled (request-based billing: no work is left for after a response, 4.2.3), startup CPU boost, at most 3 instances, a startup probe on `GET /health` every 5 s for up to 2 minutes, and the minimum instances of `CLOUD_RUN_MIN_INSTANCES` (1 during user testing, NFR-PF-5). Each revision is named after the commit, so the Cloud Run revision history and the Git history say what ran when.

Pull requests get a website preview: a Firebase Hosting channel that lasts seven days, its address in the `website preview` job's summary. The `image` job of CI builds the container and runs the smoke test against it in memory mode on every pull request, so a broken Dockerfile never reaches `main`.

## Operating

- **Rollback**: traffic back to the previous revision; the commit it ran is in its name.

  ```bash
  gcloud run services update-traffic crowdtrust-api --region asia-southeast1 --to-revisions <revision>=100
  ```

- **Maintenance mode** (4.2.5): every public route answers 503 with `Retry-After: 300`, the panel shows "busy", the internal routes go on. Immediately, without a build:

  ```bash
  gcloud run services update crowdtrust-api --region asia-southeast1 --update-env-vars MAINTENANCE_MODE=true
  ```

  The next merge deploys the file's value again, so set `MAINTENANCE_MODE` in `config/prod.env` too when the mode must outlast it, and back to `false` after.
- **Logs**: Cloud Logging, `resource.type="cloud_run_revision"`. Every line the service writes is a JSON object (`jsonPayload`): a request line with `path`, `status` and `ms`, or an event with `event` (`degraded_check`, `external_failure`, `chain_balance_low`, …); no IP, email or post text (4.1.7). `LOG_LEVEL` in `config/prod.env` sets the level.
- **A model release** (UC-11): the Machine Score Lead uploads the weights to the bucket under a version prefix and opens a pull request that changes `ml/MODEL_MANIFEST.json` (`.github/scripts/fetch_models.py` describes it: version, bucket, each file's path and SHA-256). CD downloads the files, stops on a wrong hash, bakes them into the image, and the revision reports the version in `/health` and in every score's `model_version`.
- **Changing a setting**: a pull request on `config/prod.env`; the merge deploys a revision with it. Secrets: a new version in Secret Manager, then any deployment (`docs/runbook.md`).
- **Backups** (4.2.5): daily, kept 14 days, and point-in-time recovery for 7 days; restoring writes a new database, after which CD's fourth step redeploys the rules, indexes and TTL.
- **Rate limits** (4.1.7, C.2): the seven numbers are keys of `config/prod.env` (`CHECKS_PER_MINUTE`, `CHECKS_PER_DAY`, `VOTES_PER_MINUTE`, `VOTES_PER_DAY`, `REPORTS_PER_MINUTE`, `REPORTS_PER_DAY`, `FEEDBACK_PER_MINUTE`); the user test shares one address, so they are changed there, without a code change, and the next deployment applies them. The counts live in the `rate_limits` collection, so every instance of the revision shares them.

## Not automated

Budget alerts, the uptime check and the alerting policies of table 4.10 are created in the console during the user-testing milestone; the two test accounts of 4.3.4 and the Chrome Web Store listing are made by hand.
