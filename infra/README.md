# infra/ — The once-only resources of the production project

System design 4.1.9: what is created once per environment, not rebuilt by each deployment, is made by these scripts, in order, by an owner of the Google Cloud project with `gcloud` signed in. Each reads `config/prod.env` (or the copy `CROWDTRUST_ENV_FILE` names, for the rehearsal of `docs/decommissioning.md` in a throwaway project) and is safe to run again. The full walk-through is `docs/setup/deployment.md`.

| Script | Creates |
|---|---|
| `01-project.sh` | The APIs, the Container Scanning API among them (every image pushed is scanned); the Artifact Registry repository with `cleanup-policy.json` (the five newest images stay); the Firestore database with daily backups and point-in-time recovery; the model weights' bucket; the log bucket `crowdtrust-logs` in the region, kept 30 days, with the `_Default` sink pointed at it (4.1.7, C.2); the Data Access audit logs of Firestore and Secret Manager, merged into the project's IAM policy by `audit_logs.py`, the two services exempted from Firestore's (C.2); the five service accounts and their roles: `crowdtrust-api` (the public service: Firestore, Firebase Authentication admin, logs) and `crowdtrust-jobs` (the internal service: Firestore, logs), the scheduler's, the deployer's and the previews' |
| `02-secrets.sh` | The four secrets' containers in Secret Manager, each readable by the service that needs it (the public service `audit-hmac-key` and `factcheck-api-key`, the internal one all four, 4.1.7); the values are added by hand |
| `03-github.sh` | GitHub Actions' identity: the workload identity pool and provider, and who may act as the deployer (main) and as the preview account (pull requests) |
| `04-scheduler.sh` | After the first deployment: Cloud Run Invoker on the internal service `crowdtrust-jobs` for the scheduler's account, and the three Cloud Scheduler jobs that call its routes with OIDC tokens; run again when a schedule changes |
| `05-test-accounts.sh` | The accounts of the tests in Firebase Authentication, made by `accounts.py` (4.3.5): `accounts <verified> <unverified>`, the two test accounts, one with its email verified and one without; `participant <email> <number>`, a participant of the user test with the custom claim `participant`. Addresses are arguments; a new account's password is printed once |
| `maintenance.sh on\|off` | Maintenance mode (4.2.5): pauses the three jobs and sets `MAINTENANCE_MODE=true` on both services, or the reverse; a new revision of the running image, no build (`docs/runbook.md`, section 2) |
| `config.py` | The names everything agrees on (service accounts, image, the two services' URLs, the secrets each service gets), derived from `config/prod.env`; `runtime-yaml public` and `runtime-yaml internal` print each service's environment; `check` runs in CI |
| `lib.sh` | Shared by the scripts: reads the configuration, never touches the admin's gcloud settings |

Not here: the contract's deployment to Sepolia (`chain/deploy.py`, `docs/chain/README.md`), the Firebase console steps of `docs/setup/firebase.md`, and the Chrome Web Store upload, which a person does.
