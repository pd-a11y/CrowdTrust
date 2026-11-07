# infra/ — The once-only resources of the production project

System design 4.1.9: what is created once per environment, not rebuilt by each deployment, is made by these scripts, in order, by an owner of the Google Cloud project with `gcloud` signed in. Each reads `config/prod.env` and is safe to run again. The full walk-through is `docs/setup/deployment.md`.

| Script | Creates |
|---|---|
| `01-project.sh` | The APIs; the Artifact Registry repository with `cleanup-policy.json` (the five newest images stay); the Firestore database with daily backups and point-in-time recovery; the model weights' bucket; the four service accounts and their roles |
| `02-secrets.sh` | The four secrets' containers in Secret Manager, readable by the service; the values are added by hand |
| `03-github.sh` | GitHub Actions' identity: the workload identity pool and provider, and who may act as the deployer (main) and as the preview account (pull requests) |
| `04-scheduler.sh` | The three Cloud Scheduler jobs that call the internal routes with OIDC tokens; run again when a schedule changes |
| `config.py` | The names everything agrees on (service accounts, image, the service's URL, the secrets), derived from `config/prod.env`; `check` runs in CI |
| `lib.sh` | Shared by the scripts: reads the configuration, never touches the admin's gcloud settings |

Not here: the contract's deployment to Sepolia (`chain/deploy.py`, `docs/chain/README.md`), the Firebase console steps of `docs/setup/firebase.md`, and the Chrome Web Store upload, which a person does.
