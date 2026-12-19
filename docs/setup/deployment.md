# Deploying CrowdTrust: from the repository to Cloud Run, Firebase Hosting and the Chrome Web Store

System design 4.1.9 and figure 4.10. One production environment in one Google Cloud project (C-4); every merge to `main` deploys; nothing in the repository, in CI or on a laptop is a key (NFR-SC-2). This page is the one-time setup by an owner of the project, then what happens on each merge and how to operate it. The runbook is `docs/runbook.md`, the end of the project `docs/decommissioning.md`.

## The shape

| | Where | Made by |
|---|---|---|
| Settings that are not secrets | `config/prod.env`, one file, every key listed | pull requests |
| The three secrets (4.1.7): the Sepolia signing key, the RPC URL, the fact-check API key | Secret Manager, injected into each service's revision as environment variables: the public service gets the fact-check key, the internal one all three | an admin, by hand, once |
| The web API key (public, but rejected by the hygiene check) | the GitHub Actions secret `VITE_FIREBASE_API_KEY` | an admin, once |
| Once-only resources: APIs, image repository, database, bucket, service accounts, secrets' containers, GitHub's identity, scheduler jobs, the metrics, alerts, uptime check and budget of table 4.10 | the Google Cloud project | `infra/` scripts, run again when something changes |
| The backend's image, the database's rules, indexes and TTL, a revision of each of the two Cloud Run services, the website, the extension package | built and deployed by `.github/workflows/cd.yml` | every merge to `main` |
| The contract on Sepolia | `chain/deploy.py` (`docs/chain/README.md`) | an admin, once |
| The extension in the Chrome Web Store | the package CD builds, uploaded by a person (each update is reviewed) | the Extension and Backend Lead |

One image runs as two Cloud Run services (figure 4.2, C.2), so that the signing key never sits in the process that faces the internet (4.1.7):

| | `crowdtrust-api` | `crowdtrust-jobs` |
|---|---|---|
| `SERVICE_ROLE` | `public`: the public routes; `/internal/*` answers 404 | `internal`: the three routes Cloud Scheduler calls; every other path answers 404 |
| Reached by | the internet (`--ingress all`, unauthenticated calls allowed) | Cloud Scheduler only (`--ingress internal`, no unauthenticated calls; `crowdtrust-scheduler` holds Cloud Run Invoker on it, and the application checks its OIDC token again) |
| Service account and roles | `crowdtrust-api`: Firestore, Firebase Authentication admin (DELETE /me), logs | `crowdtrust-jobs`: Firestore, logs |
| Secrets | `factcheck-api-key` | all three |
| Cloud Run (C.4) | request timeout 60 s, at most 3 instances, concurrency 8, minimum `CLOUD_RUN_MIN_INSTANCES` | request timeout 15 min (the scheduler's attempt deadline), 1 instance, concurrency 3, minimum 0 |

Both: 1 vCPU and 2 GiB, request-based billing, a startup probe on `GET /health`. `/health` answers on both services.

CD, seven steps: the model manifest is read and the weights downloaded and checked against their SHA-256; the image is built, tagged with the commit and pushed to Artifact Registry, and its vulnerability scan by Artifact Analysis is awaited (at most 15 minutes): a HIGH or CRITICAL finding that is not accepted, or no finished scan, stops the deployment before anything is deployed (4.3, appendix D; how a finding is accepted, and which can be, is below); the golden samples of `tests/golden/` are then checked inside that image by `tools/golden.py`, the two folders mounted read-only so that the image gains no test file, and a sample outside its range, or a real model without its twenty samples, stops it too (4.3.2; they are not run again in the smoke test, for the reasons `tests/golden/README.md` gives); the database's rules, indexes and TTL policy (on `expires_at` in `checks`, `reports`, `factcheck_cache`, `rate_limits` and `users`, where only the tombstone of a deleted account has the field) are deployed from the files in the repository; each of the two services gets a revision with no traffic, the public one is smoke-tested at a tagged address (`tools/smoke.py`), the internal one, which the runner cannot reach, passes its startup probe or the deployment stops, and only then do both get all traffic; the website is built and published to Firebase Hosting; the extension is built with its fixed key and packaged. GitHub Actions gets short-lived credentials through workload identity federation. While `GCP_PROJECT_ID` in `config/prod.env` is empty the workflow does nothing, so the repository works without a project.

The image scan's accepted findings are in `.github/image-scan-accepted.toml`, each with the last day it counts and a reason; its head says what may go in. The list is only for the base image's findings that its distribution has not fixed yet: a finding is let through when, for every package it affects, the package is one of the operating system, the scan says there is no fix, and an entry that has not expired names the finding and the package. Everything else still stops the deployment: a Python package (pip in the base image included), a finding with a fix, an expired entry, a list with a mistake in it. When the step stops a run, each error line names the finding, its package and why; for one that says "no fix yet, and no entry accepts it", look it up in the [Debian security tracker](https://security-tracker.debian.org/tracker/), and add the entry in a pull request, with the tracker's link as the reason and a date as near as the fix is expected. Merging it starts a new run; a rerun of the failed one would read the old list. The findings let through are warnings of every run and a table in its summary, and an entry that matches nothing any more is a warning to remove it. The dependency audits of CI (`pip-audit`, `npm audit`) do not read the list.

## Once per project

Needs: an owner of the Google Cloud project with the `gcloud` CLI signed in (`gcloud auth login`), Python 3.12, Node 22, Bash (Git Bash on Windows).

1. **The project.** Create it in the Firebase console (that makes the Google Cloud project with Hosting and Authentication available), with the default resource location `asia-southeast1`, and link billing. Set up sign-in as `docs/setup/firebase.md` says; its steps 1 and 3 give the web app's config and the extension's fixed key, which the file below needs. Then open Hosting in the Firebase console and look at the default site: it must exist (a new project shows Get started instead: click through it to the end, and run none of the commands it shows; CD cannot make the site), and its id must be the project's id, since `VITE_WEB_BASE_URL`, the allowed origins and the address of the password-reset page all assume `https://<project id>.web.app`. Firebase gives the site a suffix when that id is taken. If it did, every `https://<project id>.web.app` of this guide is the site's own address instead, and step 6 writes `config/prod.env` with it.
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

   Each secret is readable by the service that needs it: the public service's account `factcheck-api-key`, the internal one's all three. A project where an earlier version of the script gave the public account the chain's secrets too loses that account's access to `chain-private-key` and `chain-rpc-url` on the next run. Then add the values from a shell, never through the repository, each once it is at hand: both services start without any of them (without an RPC URL nothing is sent to the chain, and CD binds a secret only once it has a version). The script's last lines say which value goes into which secret. For each, read the value without showing it, so that it is neither on the screen nor in the shell's history, then send it:

   ```bash
   read -rs VALUE
   printf '%s' "$VALUE" | gcloud secrets versions add <secret> --data-file=- --project <project id>
   ```

   Run them in a POSIX shell (Git Bash on Windows): PowerShell adds a line end to what it pipes to a program, and Secret Manager keeps the bytes it is given. `printf '%s'` writes the value without one, which `echo` would not; the services drop white space at both ends of each secret in any case (`backend/adapters/keys.py`).

   A project set up earlier also holds `audit-hmac-key`, the key the posts' pseudonyms were once derived from. No service reads it now: a pseudonym is random (4.1.8.5). CD's next deployment of each service leaves it out. The script prints the command that deletes it, to run once both services run such a revision, and deletes nothing itself.

5. **GitHub's identity.**

   ```bash
   infra/03-github.sh
   ```

   It prints `GCP_WORKLOAD_IDENTITY_PROVIDER=…`: put that line in `config/prod.env`. The provider accepts a token of any branch or pull request of this repository, and of no other repository: that is its condition. Who may act as which account is the bindings': only a token of `main` may act as `crowdtrust-deploy`, and a token of any other branch or of a pull request only as `crowdtrust-preview`. C.2 says the federation accepts only `main`'s tokens; it is the deployer's binding that does so, since pull requests need a token of their own for the website's preview (4.1.9). A fork has no identity at all. In the GitHub repository, add the Actions secret `VITE_FIREBASE_API_KEY` (the web API key from the Firebase web app's config).
6. **The rest of `config/prod.env`.** `python infra/config.py env` prints the public service's URL (`SERVICE_URL`, Cloud Run's deterministic address): it is `VITE_API_BASE_URL`. `JOBS_SERVICE_URL`, the internal service's, is what the scheduler calls; nothing else needs it. `VITE_WEB_BASE_URL` is `https://<project id>.web.app`; `CROWDTRUST_ALLOWED_ORIGINS` is that, `https://<project id>.firebaseapp.com` and `chrome-extension://<extension id>`; the `VITE_FIREBASE_*`, `VITE_GOOGLE_OAUTH_CLIENT_ID` and `VITE_EXTENSION_PUBLIC_KEY` values come from `docs/setup/firebase.md`; `VITE_FIREBASE_AUTH_DOMAIN` is the website's own host, `<project id>.web.app`, whose handler is one of the sign-in's redirect addresses (its step 2). Open the pull request; CI checks the file.
7. **The first deployment.** Two things come before the merge that names the project, and CD stops without each: the provider's line of step 5 in `config/prod.env` (the first job stops with an error that names `infra/03-github.sh`) and the Actions secret `VITE_FIREBASE_API_KEY` of step 5 (the website's and the extension's builds stop before building). Merge; the CD workflow runs and creates both services. `gcloud run deploy` refuses `--no-traffic` when it creates a service, since there is no earlier revision to keep the traffic on, so CD first asks whether each service exists: one that does not gets its first revision with all traffic and without the smoke tag, and the public one is smoke-tested at its own address. No client calls either before the test: the website is published after this job, and the scheduler's jobs come with step 8. The run's summary names both services' revisions and the website. Later deployments keep the traffic on the old revisions until the public smoke test passes and both new revisions started; the smoke test fails the deployment if the public revision does not start, cannot reach Firestore, has the wrong origins or answers an internal route.
8. **The scheduler.**

   ```bash
   infra/04-scheduler.sh
   ```

   After the first deployment, since it needs `crowdtrust-jobs` (it stops with a message, changing nothing, while the service is not there). It grants `crowdtrust-scheduler` Cloud Run Invoker on `crowdtrust-jobs` and makes the three jobs of `config/prod.env`'s schedules, calling the internal service's routes with OIDC tokens for its URL (NFR-SC-5), with an attempt deadline equal to its request timeout; run it again whenever a schedule changes.
9. **Monitoring** (4.2.5, table 4.10). After the first deployment and the scheduler, since the uptime check needs the public service's address. Notification channels exist only in gcloud's beta commands, so the SDK needs its beta component first: `gcloud components install beta`, once. Without it gcloud would ask, in the middle of a command, whether to install it; the script looks first and stops with that command instead. An SDK installed by a package manager has no component manager: the script cannot look then, and goes on. `infra/monitoring.py` holds the table; the script makes what it prints:

   ```bash
   infra/06-monitoring.sh channels <email of the Extension and Backend Lead> <email of the Coordinator and Test Lead>
   infra/06-monitoring.sh apply
   infra/06-monitoring.sh uptime
   infra/06-monitoring.sh budget <billing account id> <amount> <currency>
   ```

   `channels` makes an email notification channel for each address that has none (the beta command group: channels have no GA form). For the console's mobile app, the second way table 4.10's alerts arrive, install the Google Cloud console app on the phone of the person on call and select the project in it: the app makes its own channel. `apply` makes the log-based metrics (each counts one event of the service's JSON lines, `backend/README.md`) and the alert policies, each sending to every channel of the project; a policy file replaces the whole policy, so run `apply` and `uptime` again after a channel is added, the mobile app's included. The first `apply` on a project can stop at a policy with `Cannot find metric(s) that match type`: alerting can take up to ten minutes to know a log-based metric that was just made. Wait ten minutes and run `apply` again; it updates the metrics and makes the policies still missing. `uptime` makes the uptime check, an HTTPS GET of `/health` on the public service every 5 minutes with 10 seconds to answer, and its policy: Google's sample policy for an uptime check, more than one checker location failing for 10 minutes, which is the nearest form to table 4.10's two failures in a row. `budget` makes the monthly budget of the project on the billing account (Billing Account Administrator needed there), with emails at 50%, 90% and 100% of the actual spend and 100% of the forecast, to the account's administrators and to the project's email channels, the first five (a budget takes no other kind of channel, and no more than five); it is made once and not without an email channel, so `channels` comes before it. The design gives no amount, so it is an argument, as are the account's id and the addresses: none of them is in the repository. Each command is safe to run again: what exists is updated (the budget is left as it is), nothing is deleted. The script needs bash 4.4 or newer (`bash --version`), for the option that makes a failing command inside `$(...)` stop it; an older bash stops at that option, before anything is made. The alerts on availability and on `rate_limited` are for the user test only and are created off: `infra/06-monitoring.sh user-test on` when it starts, `off` when it ends; `apply` keeps whichever state they are in. `docs/runbook.md`, section 1, lists every alert and where to look.

   The definitions are tested against the lines the service writes and against the documented rules (`tests/deploy/test_monitoring.py`), and the script against a stand-in for `gcloud`. On the real project, on 1 December 2026, the four commands made everything in one run, and these held: the service's lines arrive with their fields in `jsonPayload` and their `severity`, on `resource.type="cloud_run_revision"`; the metrics count the lines the `_Default` sink sends to the regional bucket, since the alert on the chain's backlog opened from such a line and its mail arrived; the scheduler's attempts are in the log `cloudscheduler.googleapis.com/executions`, on the resource type `cloud_scheduler_job`, their `jsonPayload.jobName` ends with the job's name, and a successful `AttemptFinished` has no `status`. Still to confirm:

   - A failed attempt of Cloud Scheduler: that it is `jsonPayload."@type"="type.googleapis.com/google.cloud.scheduler.logging.AttemptFinished"` with a `status`. The documentation names only the `@type`; correct `crowdtrust_scheduler_failed_attempts` in `infra/monitoring.py` if it differs, and run `apply` again.
   - Cloud Run's refusal for lack of an instance: which log and which field carry "The request was aborted because there was no available instance" with status 429. The filter of `crowdtrust_platform_refusals` matches the text anywhere in the entry, since the documentation does not name the field.
   - The forms the documentation does not show: that the `--filter` on `displayName` finds an uptime check, which a second `uptime` that prints "exists" shows; that `--format 'value(enabled)'` prints the state of a policy. That the filter finds a policy, and that `gcloud logging metrics describe` fails for a metric that is missing, held on the real project: a second `apply` printed only "updated". If `uptime` stops because the check it has just made is not listed, read its message before running it again: with a filter that finds nothing, every run adds a check.
   - The budget's fields. `budget` reads the billing account's budgets as JSON (`gcloud billing budgets list --format=json`) and takes as this project's the one of its display name whose `budgetFilter.projects` names the project, as `projects/<id>` or `projects/<number>`. The display name is the same in every project, so the budget of a throwaway project on the same account (`docs/decommissioning.md`) does not count. `displayName` and `budgetFilter.projects` are the Budget API's fields, which the command's reference page does not list: a second `budget` that prints "exists" confirms them, and one that makes a second budget shows they are named otherwise.
   - Firestore's metrics. The alert on Firestore's use reads `document/read_ops_count`, `write_ops_count` and `delete_ops_count` on the resource `firestore.googleapis.com/Database`, which Google's page on Firestore's metrics recommends because it tells the databases apart: the default one and one restored later alike. After the first day, look at the alert's chart: a line for the database. If `apply` refuses the policy, or the chart stays empty, the older `document/read_count`, `write_count` and `delete_count` on `firestore_instance` are the ones to fall back on; they have no label for the database.
   - The failure drill of 4.3.4 is the test of the alerts themselves: each alert of table 4.10 for the dependency it breaks arrives within 15 minutes (`user-test on` first, for the two of the user test).
10. **The accounts of the tests** (4.3.5). With Email/Password sign-in on (`docs/setup/firebase.md`), `firebase-admin` installed (`pip install -r backend/requirements.txt`) and `gcloud auth application-default login` done:

   ```bash
   infra/05-test-accounts.sh accounts <email of the verified one> <email of the unverified one>
   infra/05-test-accounts.sh participant <email> <number>
   ```

   The first makes the two test accounts, one with its email marked verified and one without; the second makes a participant's account of the user test when it is missing (the participant verifies the address as anyone who signs up does) and sets its custom claim `participant` to the number, which the backend reads from the token. The addresses are given on the command line and never kept in the repository. A new account's password is printed once and stored nowhere: hand it over privately. An account that exists is left as it is, apart from the participant number.

   `firebase-admin` must be in the Python the scripts run: the first of `python3` and `python` on PATH that starts, which can be another one than the backend's (Anaconda's, say). When it cannot import `firebase_admin`, the script stops before it changes anything, names the interpreter it found, and says to install `backend/requirements.txt` into it or to put the Python that has it first on PATH.
11. **Sepolia** (when the chain goes live): `docs/chain/README.md`. The signing key and the RPC URL go into Secret Manager as `chain-private-key` and `chain-rpc-url`, the contract's address and its deployment block into `config/prod.env` (`CHAIN_CONTRACT_ADDRESS`, `CHAIN_FIRST_BLOCK`), the table of `docs/chain/README.md` and the root `README.md`'s link and check command, in one change (`docs/chain/README.md`, "Deploying a contract", step 5), and the next merge deploys a revision that sends. The nightly audit check reads the chain through a node of its own: a Sepolia node's address goes into the repository's GitHub Actions secrets as `SEPOLIA_RPC_URL` (Settings, Secrets and variables, Actions); it reads only, so a different provider's key than the service's is best.
12. **The extension.** Download `crowdtrust-extension-<commit>.zip` from the CD run, under Artifacts, and upload it as it is to the Chrome Web Store (unlisted; the same key as `docs/setup/firebase.md`, step 3, keeps the ID). Each update is reviewed; the fall-back is to load the unpacked package (R12). The website carries the same package at `/crowdtrust-extension.zip`, and its page `extension.html`, where the footer's Get the Chrome extension leads, says how to install it; once the extension is in the store, that link is the store's.

## Every merge to main

`.github/workflows/cd.yml`, about ten minutes. Each revision's environment is exactly the service's section of `config/prod.env` plus the project and its `SERVICE_ROLE`, and for the internal service the scheduler's audience and account (`python infra/config.py runtime-yaml public` and `… internal` print them); the image is tagged with the commit, and the settings are those of 4.1.9 and C.4: 1 vCPU and 2 GiB, CPU only while a request is handled (request-based billing: no work is left for after a response, 4.2.3), startup CPU boost, a startup probe on `GET /health` every 5 s for up to 2 minutes; for the public service concurrency 8, a 60-second request timeout, at most 3 instances and the minimum of `CLOUD_RUN_MIN_INSTANCES` (1 during user testing, NFR-PF-5); for the internal one concurrency 3, a 15-minute request timeout (a daily task may run minutes), one instance at most and none when idle. Each revision is named after the commit, so the Cloud Run revision history and the Git history say what ran when.

The database step only adds (4.1.9): it runs before the traffic moves and is not rolled back with it, so it creates new indexes and deploys the rules, and never deletes an index or a field setting that the file no longer has (the deploy runs without `--force`). An index that a release stopped using is deleted by hand, in a later release, once the revision that used it no longer serves:

```bash
gcloud firestore indexes composite list --database <FIRESTORE_DATABASE> --project <project id>
gcloud firestore indexes composite delete <index id> --database <FIRESTORE_DATABASE> --project <project id>
```

Pull requests get a website preview: a Firebase Hosting channel that lasts seven days, its address in the `website preview` job's summary. The `image` job of CI builds the container and runs the smoke test against it in memory mode on every pull request, so a broken Dockerfile never reaches `main`.

## The website's content security policy

4.1.7, table 4.6: the website configures a content security policy on Firebase Hosting. `firebase.json` sends it with the site's own pages, `/` and `/*.html`, built only from what the site loads:

| Directive | Allows | Why |
|---|---|---|
| `default-src` | `'self'` | anything not named below comes from the site or not at all |
| `script-src` | `'self'`, the sha256 of the home's inline head script, `https://apis.google.com` | the pages' modules; the head script that asks for the example's replay before the first paint; the script the Firebase sign-in loads for Google's popup and its frame (`gapiScript` in the Firebase Auth SDK) |
| `style-src`, `style-src-elem`, `style-src-attr` | `'self' 'unsafe-inline'`; `'self'`; `'unsafe-inline'` | stylesheets from the site only; the `style` attributes scripts set (a progress bar's width, the score's position, the reasons' bars) are allowed; a browser that knows neither of the two newer directives falls back to the first |
| `img-src` | `'self' data:` | the ruler's mask in the design's CSS is a data URI |
| `font-src` | `'self'` | the fonts are the site's own files |
| `connect-src` | `'self'`, the API's origin, `https://identitytoolkit.googleapis.com`, `https://securetoken.googleapis.com` | the API, and the only two APIs the web API key may call (C.2) |
| `frame-src` | `https://` and the sign-in domain | the sign-in's frame at `/__/auth/iframe` on `VITE_FIREBASE_AUTH_DOMAIN` (C.2) |
| `object-src`, `base-uri`, `form-action`, `frame-ancestors` | `'none'`, `'none'`, `'self'`, `'none'` | no plug-ins, no other base address, no form sent elsewhere, no page framing the site |

No `'unsafe-eval'`, no inline script but the one by its hash, no wildcard. The policy and `X-Frame-Options: DENY` are not on `**`: Hosting serves the sign-in's own pages under `/__/auth/` on the same host, and the sign-in puts one of them in a frame, so neither header may reach them. `X-Content-Type-Options` and `Referrer-Policy` stay on every path.

**The two addresses are filled at deployment.** Hosting substitutes nothing, so the repository's `firebase.json` holds `__API_ORIGIN__` in `connect-src` and `__AUTH_DOMAIN__` in `frame-src`. Before publishing, CD's web job and CI's `website preview` job run `python infra/config.py hosting-headers`, which writes the origin of `VITE_API_BASE_URL` (scheme and host, no path) and `VITE_FIREBASE_AUTH_DOMAIN` into the file. It writes nothing, and the job stops, when either is empty, the API's address is not `https://`, or the domain is not a bare host name.

**The pages are asked for again on each visit.** Hosting's own default lets a browser keep a page for an hour, in which it would show the release before, and name script files that Hosting no longer has. `firebase.json` sends `Cache-Control: no-cache` with the site's own pages: the browser asks whether the page has changed, and Hosting answers 304 when it has not. The files under `/assets/` carry their content in their names and are kept for a year.

**The build checks the pages against the policy.** `npm run build` in `web/` runs `shared/vite/check-dist.mjs --policy ../firebase.json`: an inline script whose hash is not in `script-src` fails the build, which prints the hash to put there; so do a script or stylesheet from another site, a `<style>` element, an `on…=` handler or a `style=` attribute in the HTML, and a page in a folder of the site, where Hosting would not send the policy (it is sent with `/` and `/*.html`). The `csp` project of the website's browser tests serves the built site with these headers (`web/README.md`).

**To try on a preview channel once the project exists.** The tests use the fake sign-in, so the real one has not run under the policy. On a pull request's channel, with the browser's console open:

- Google sign-in by popup, on a desktop;
- email sign-up, and the links in the verification and the password-reset emails (`new-password.html`);
- the token's renewal after an hour (a vote after the page has stayed open that long);
- `https://<sign-in domain>/__/auth/handler` still loads;
- the headers themselves: `curl -sI https://<channel>/` and `curl -sI https://<channel>/result.html` show `content-security-policy`, and `curl -sI https://<sign-in domain>/__/auth/handler` does not.

**To try on the live site.** Google's full-page redirect, which phones use and a desktop browser that blocks the popup (4.1.7, C.2), can be tried only on `https://<project id>.web.app`. A preview channel's host is another site than the sign-in domain, as `localhost` and the `firebaseapp.com` host are, so a browser that blocks third-party storage gives the sign-in's frame none there, and the redirect comes back signed out where the live site's would not. By hand, on one Android phone with Chrome and one iPhone with Safari (4.3.2, UC-06), and on a desktop browser set to block pop-ups:

- on a result, signed out: Real or Fake, then Continue with Google. The page goes to Google and comes back to the result, signed in, and the vote is sent once: the result says so, and loading the page again sends nothing;
- Back, or Cancel, on Google's page: the result shows "Sign-in cancelled. Your vote wasn't sent.", and its buttons answer;
- Sign in in the header, without a vote: the page comes back signed in.

The links sent to participants name only this host (4.1.7).

If the sign-in's script or frame is refused, the console names the directive and the host: add that host to the directive in `firebase.json`. `docs/setup/firebase.md` does not turn on reCAPTCHA for email sign-in; turning it on would make the SDK load `https://www.google.com/recaptcha/`, which the policy refuses until it is added.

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
- **Alerts** (table 4.10): `docs/runbook.md`, section 1, lists them. The two of the user test, availability and `rate_limited`, are switched with `infra/06-monitoring.sh user-test on` and `off`; a change to a threshold or a filter is a pull request on `infra/monitoring.py`, then `infra/06-monitoring.sh apply`.
- **A model release** (UC-11): the Machine Score Lead uploads the weights to the bucket `MODEL_BUCKET` names, in a folder named after the version, and opens a pull request that changes `ml/MODEL_MANIFEST.json` and the golden samples (`.github/scripts/fetch_models.py` describes the manifest: version, bucket, C0 and each file's path and SHA-256; `docs/setup/model.md` is the whole handover, with the two roles the owner gives that account on the bucket). CD downloads the files, stops on a wrong hash, bakes them into the image, and the public service loads them once at start; the internal service loads no content model. The revision reports the version in `/health` and in every score's `model_version`.
- **Changing a setting**: a pull request on `config/prod.env`; the merge deploys a revision with it. Secrets: a new version in Secret Manager, then any deployment (`docs/runbook.md`).
- **The nightly audit check** (4.3.1, 4.3.5 item 10): `.github/workflows/audit-nightly.yml`, every night at 01:30 Malaysian time, runs `tools/verify_audit.py` for yesterday against `VITE_API_BASE_URL` and the contract in use, `CHAIN_CONTRACT_ADDRESS`, one contract a run (4.2.5.4), on the post `VITE_EXAMPLE_POST_ID`: steps 1 to 3 on the post's history, step 4 on yesterday's own tree against every `DayRecorded` event the contract holds for that day, which fails when there is more than one, since the service records a day's root once on a contract. It reads the contract's events from its deployment block, `CHAIN_FIRST_BLOCK`, `CHAIN_LOG_SPAN` blocks a query when that is set and 2,000 otherwise; it does nothing while `GCP_PROJECT_ID`, `VITE_API_BASE_URL`, `CHAIN_CONTRACT_ADDRESS`, `CHAIN_FIRST_BLOCK` or `VITE_EXAMPLE_POST_ID` is empty. A failed run is the alarm (`docs/runbook.md`, section 1); its summary has the steps' lines.
- **The freeze of the user test** (4.1.9, 4.3.5 item 13): `FREEZE=true` in `config/prod.env`, by a pull request, before the user test starts. From then on CI's `hygiene` job fails a pull request that changes `PARAMS_VERSION`, `CROWD_K`, `NEW_ACCOUNT_CAP` or `ml/MODEL_MANIFEST.json` (`.github/scripts/freeze_guard.py`), so only bug fixes ship. A change that must ship anyway goes in a pull request that also sets `FREEZE=false`: the line in its diff is where the new period of data starts, and the user test's records say so.
- **Backups** (4.2.5): daily, kept 14 days, and point-in-time recovery for 7 days, both on the database `FIRESTORE_DATABASE` names (`infra/01-project.sh`). Two ways back (`docs/runbook.md`, sections 10 and 11): `infra/restore.sh` writes the whole database, from a backup or as it was at a minute, into a new database, which `FIRESTORE_DATABASE` then names, so that the next merge deploys the rules, indexes and TTL policies to it (CD's fourth step writes the id into `firebase.json` first, `python infra/config.py firestore-database`) and points both services at it; `tools/repair_from_pitr.py` writes a few documents back as they were at a minute.

  None of this has been run on a real project. The restore drill of readiness item 4 (4.3.5), on a temporary database in maintenance mode with the contract replaced, must try: `databases restore` and `databases clone`, what each prints and whether it returns before the database is written (the scripts' forms follow the gcloud reference pages, which show neither; the operation's `done` field, which the script asks for until it is true, is documented: the page of `operations list` filters on it); the check that the revision which serves each service is the maintenance one, read from `status.latestCreatedRevisionName` and `status.latestReadyRevisionName` of `gcloud run services describe`; a read at a past minute with the Python client's `read_time` on a plain document read, which the client's reference allows and Google's point-in-time recovery guide says must go through a read-only transaction (the emulator documents neither, so the tests use a stand-in), and what the server answers for a minute from before the database's `earliestVersionTime` (`docs/drills.md`, "The restore drill", steps 2 and 6). The rules, indexes and TTL policies deployed to a named database, whose `database` key in `firebase.json` comes from firebase-tools' schema, not from a product page, are not tried by the drill: they are deployed only by the merge of the restore's own pull request (`docs/runbook.md`, section 10, step 8), which would also move both services to the temporary database, so the first real restore is the first to try them.
- **Rate limits** (4.1.7, C.2): the seven numbers are keys of `config/prod.env` (`CHECKS_PER_MINUTE`, `CHECKS_PER_DAY`, `VOTES_PER_MINUTE`, `VOTES_PER_DAY`, `REPORTS_PER_MINUTE`, `REPORTS_PER_DAY`, `FEEDBACK_PER_MINUTE`); the user test shares one address, so they are changed there, without a code change, and the next deployment applies them. The counts live in the `rate_limits` collection, so every instance of the revision shares them.

## Not automated

The console's mobile app channel (the app makes it, step 9), the people's roles of C.2 and the Chrome Web Store listing are made by hand. The alerts, the uptime check and the budget of table 4.10 are made by `infra/06-monitoring.sh` (step 9), not by CD: they are made once, like the other `infra/` scripts' resources.
