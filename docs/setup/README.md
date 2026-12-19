# From nothing to a running CrowdTrust

One page for the whole setup: in which order, on which page, what you should see there, and where each value goes. The reasons and the details are in the guides: [`deployment.md`](deployment.md) (the project, CD, the release), [`firebase.md`](firebase.md) (sign-in), [`../chain/README.md`](../chain/README.md) (Sepolia) and [`../runbook.md`](../runbook.md) (afterwards).

**To work on the code you need none of this.** The tests, the local website and the local extension run with a fake sign-in, a mock API and a store in memory: see `web/README.md`, `extension/README.md` and `backend/README.md`.

## Before you start

- A Google account that may open a billing account. Do this first: Google can refuse a new one, or ask for a verification that takes days, and steps 6 and later cannot be done without it.
- The `gcloud` CLI, signed in (`gcloud auth login`), Git, Python 3.12, Node 22 and Bash.
- **On Windows** the scripts run in Git Bash. The `bash` of PowerShell is WSL's, which is another machine. From PowerShell, in the repository's root:

  ```powershell
  & "C:\Program Files\Git\bin\bash.exe" infra/01-project.sh
  ```

- **The links below.** A Firebase link has `_` in the project's place: the console asks which project. A Google Cloud link opens the project selected at the top of the page: look at it, and at the account in the corner, before you change anything. `<project id>` stands for your project's id.

## Where each value goes

A secret goes into Secret Manager or into GitHub's secrets, never into a file of the repository, a chat or a screenshot. `python infra/config.py check`, which CI runs too, refuses a `config/prod.env` that holds one.

| Value | Where it comes from | Where it goes |
|---|---|---|
| Project id, project number | Project settings (step 1) | `config/prod.env`: `GCP_PROJECT_ID`, `GCP_PROJECT_NUMBER` |
| Web API key | the web app's config (step 3) | your local `.env`; the Actions secret `VITE_FIREBASE_API_KEY` |
| Project id, app id of the web app | the web app's config (step 3) | `config/prod.env`: `VITE_FIREBASE_PROJECT_ID`, `VITE_FIREBASE_APP_ID` |
| Sign-in domain | the website's own domain, `<project id>.web.app` | `config/prod.env`: `VITE_FIREBASE_AUTH_DOMAIN` (a local `.env` takes the one the console shows) |
| The extension's public key | `npm run key` (step 4) | `config/prod.env`: `VITE_EXTENSION_PUBLIC_KEY` |
| The extension's private key | the same command | a file **outside** the repository, backed up: every upload to the Chrome Web Store needs the same one |
| OAuth client id of the extension | step 5 | `config/prod.env`: `VITE_GOOGLE_OAUTH_CLIENT_ID`; its client secret is not used, copy it nowhere |
| The identity provider's name | `infra/03-github.sh` prints it (step 9) | `config/prod.env`: `GCP_WORKLOAD_IDENTITY_PROVIDER` |
| Fact Check Tools API key | step 12 | Secret Manager: `factcheck-api-key` |
| The wallet's private key | step 18 | Secret Manager: `chain-private-key` |
| RPC URL; it holds the provider's key | step 18 | Secret Manager: `chain-rpc-url` |
| Another provider's RPC URL, for the nightly check | step 18 | the Actions secret `SEPOLIA_RPC_URL` |
| The contract's address and first block | `chain/deploy.py` (step 18) | `config/prod.env`: `CHAIN_CONTRACT_ADDRESS`, `CHAIN_FIRST_BLOCK`; the same in `docs/chain/README.md`'s table and the root `README.md` (`docs/chain/README.md`, "Deploying a contract", step 5) |

## The order

Before the first deployment:

| | Do | Where | Done when |
|---|---|---|---|
| 1 | Create the project. Choose `asia-southeast1` as the default resource location: it cannot be changed later | [Firebase console](https://console.firebase.google.com) | [Project settings](https://console.firebase.google.com/project/_/settings/general) show the id and the number |
| 2 | Link billing (the Blaze plan) | the plan's name in the Firebase console, or [Billing](https://console.cloud.google.com/billing) | the project says Blaze |
| 3 | Add a web app; turn on Email/Password and Google (`firebase.md`, steps 1 and 2) | [Project settings](https://console.firebase.google.com/project/_/settings/general), [Sign-in method](https://console.firebase.google.com/project/_/authentication/providers) | both providers say Enabled, Email link is off |
| 4 | Fix the extension's ID: `npm run key -- ../../crowdtrust-extension-key.pem` in `extension/` (`firebase.md`, step 3) | your computer | it prints the public key, the ID and a redirect address |
| 5 | The extension's OAuth client, its redirect address, the authorized domains, the web API key's restriction (`firebase.md`, steps 1, 4 and 5) | [OAuth clients](https://console.cloud.google.com/auth/clients), [Authorized domains](https://console.firebase.google.com/project/_/authentication/settings), [Credentials](https://console.cloud.google.com/apis/credentials) | the domains list `localhost`, `<project id>.web.app` and `chrome-extension://<extension id>`; the "Browser key" allows only Identity Toolkit API and Token Service API |
| 6 | Put the project's id and number into `config/prod.env` | your branch | `python infra/config.py check` passes |
| 7 | `infra/01-project.sh`: APIs, image repository, database with backups, service accounts | Git Bash | it ends with its summary; [service accounts](https://console.cloud.google.com/iam-admin/serviceaccounts) list `crowdtrust-api`, `-jobs`, `-scheduler`, `-deploy` and `-preview` |
| 8 | `infra/02-secrets.sh` (`deployment.md`, step 4); the values come with steps 12 and 18 | Git Bash | [Secret Manager](https://console.cloud.google.com/security/secret-manager) lists `chain-private-key`, `chain-rpc-url` and `factcheck-api-key` |
| 9 | `infra/03-github.sh`, its last line into `config/prod.env` | Git Bash | [Workload Identity](https://console.cloud.google.com/iam-admin/workload-identity-pools) has the pool `github` with the provider `crowdtrust` |
| 10 | Make the website's default site: **Get started**, then Next to the end. Run none of the commands it shows | [Hosting](https://console.firebase.google.com/project/_/hosting/sites) | the site's domain is `<project id>.web.app` |
| 11 | The website's sign-in address: the OAuth client "Web client (auto created by Google Service)" gets `https://<project id>.web.app/__/auth/handler` as one more redirect URI (`firebase.md`, step 2) | [OAuth clients](https://console.cloud.google.com/auth/clients) | the client lists it beside the `firebaseapp.com` one |
| 12 | Enable the Fact Check Tools API, make an API key restricted to it, add it as a version of `factcheck-api-key`. It can wait, but a key added after a deployment is only read by the next one | [the API](https://console.cloud.google.com/apis/library/factchecktools.googleapis.com), [Credentials](https://console.cloud.google.com/apis/credentials), [Secret Manager](https://console.cloud.google.com/security/secret-manager) | the secret has an enabled version |
| 13 | The Actions secret `VITE_FIREBASE_API_KEY` | GitHub: Settings, Secrets and variables, Actions | its name is listed |
| 14 | The rest of `config/prod.env` (`deployment.md`, step 6), as a pull request. **Merging it is the first deployment** | GitHub | the CD run is green; `https://<project id>.web.app` opens; the API's `/health` answers |

After it:

| | Do | Where | Done when |
|---|---|---|---|
| 15 | `infra/04-scheduler.sh` | Git Bash | [Cloud Scheduler](https://console.cloud.google.com/cloudscheduler) has three jobs, and a forced run of each succeeds |
| 16 | `infra/06-monitoring.sh`: `channels`, `apply`, `uptime`, `budget`. `gcloud components install beta` comes first (`deployment.md`, step 9) | Git Bash | [Alerting](https://console.cloud.google.com/monitoring/alerting) lists the policies, [Uptime checks](https://console.cloud.google.com/monitoring/uptime) one check, [Budgets](https://console.cloud.google.com/billing/budgets) one budget |
| 17 | The password-reset email's action URL, `https://<project id>.web.app/new-password.html`; then the test accounts, `infra/05-test-accounts.sh` (`deployment.md`, step 10) | [Templates](https://console.firebase.google.com/project/_/authentication/emails), Git Bash | a reset link opens the website's own page; the two accounts are listed under Authentication, Users |
| 18 | Sepolia: a wallet for test ETH only, test ETH from a faucet, an RPC provider, the contract, two secrets (`../chain/README.md`) | your wallet, [a faucet](https://cloud.google.com/application/web3/faucet/ethereum/sepolia), Git Bash | the contract's page on [Sepolia Etherscan](https://sepolia.etherscan.io) shows its events; a history entry says On chain |
| 19 | The extension: the zip of the CD run, to the store, or loaded unpacked | [Web Store console](https://chrome.google.com/webstore/devconsole) | its ID is the one of step 4 |
| 20 | Protect `main`: pull requests only, checks required | GitHub: Settings, Branches | a direct push is refused |

Every script may be run again: what exists is left as it is or updated. Run them from the revision you deploy.

## What can go wrong

| What you see | What it is |
|---|---|
| Hosting shows **Get started** | The default site does not exist yet. CD cannot make it: step 10 |
| Google says `redirect_uri_mismatch` | The redirect address of step 11 (the website) or step 5 (the extension) is missing, or the sign-in domain in `config/prod.env` is another than the one added |
| "Google couldn't be reached" although you are online | Often a sign-in method that is not turned on (step 3); the browser's console names Firebase's error code |
| A script stops right after the project was made, or right after it turned an API on | The resource is not settled yet. The scripts wait for the cases we met; run it again after a minute |
| A script stops at `python3` on Windows | The Store's placeholder is first on PATH. The scripts pass over it; a script of your own should too |
| A service refuses a secret that looks right | PowerShell adds a line end to what it pipes. Use Git Bash, or the console's New version |
| CD stops at the image's scan | A HIGH or CRITICAL finding: `deployment.md` says which can be accepted, and how |
| `gcloud` starts installing a component | A command group it does not have yet. Install `beta` on purpose before step 16 and answer no to any other |
| The Actions checks fail within seconds, without a log | The month's allowance is used up. A green merge button does not mean that they passed |
| A faucet asks for a balance on the main network | Use another faucet. Never buy ETH for this |
| A test network's ETH does not show in the wallet | Turn on its test networks, or look at the address on Sepolia Etherscan |

## After the first deployment, where to look

[Cloud Run](https://console.cloud.google.com/run) (the two services), [Logs](https://console.cloud.google.com/logs/query), [Alerting](https://console.cloud.google.com/monitoring/alerting), [Firestore](https://console.firebase.google.com/project/_/firestore) and [its backups](https://console.cloud.google.com/firestore/databases), [Artifact Registry](https://console.cloud.google.com/artifacts) (the images), [Billing](https://console.cloud.google.com/billing/linkedaccount), the repository's Actions page (CI, CD and the scheduled checks). What to do about what you see there is in [`../runbook.md`](../runbook.md).
