# Decommissioning checklist

System design 4.1.9, at the end of the project (C-4). The order comes from two requirements: all personal data and author reputation are deleted (NFR-PR-5), and once the HMAC key is destroyed no record on the chain can be tied to a post again (NFR-PR-7). So: stop writes first, then delete the data, and destroy the key last, because the final daily root must be computed on complete data and the key must outlive every post ID. Each step is confirmed by two people (to be confirmed).

| # | Step | Done by | Confirmed by |
|---|---|---|---|
| 1 | The user testing and the final report's data collection are complete; the date is set. The website is replaced by a notice page (`firebase deploy --only hosting` with the notice in `web/dist`); the extension is unpublished from the Chrome Web Store. | | |
| 2 | The last daily root: `POST /internal/chain/daily` (trigger `crowdtrust-chain-daily` by hand in Cloud Scheduler, or `gcloud scheduler jobs run crowdtrust-chain-daily --location asia-southeast1`) and `POST /internal/chain/batch` until `RunSummary` reports nothing pending. Then pause the three jobs: `gcloud scheduler jobs pause <job> --location asia-southeast1` (or `infra/maintenance.sh on`, which also holds both services at 503, so nothing more is written). | | |
| 3 | Delete the personal data: every account in Firebase Authentication (console, or the Admin SDK), the two test accounts and the participants' accounts of `infra/05-test-accounts.sh` with them; the whole Firestore database (table 4.4), the one `FIRESTORE_DATABASE` in `config/prod.env` names: `gcloud firestore databases delete --database=<FIRESTORE_DATABASE>`, and every earlier database a restore left behind (`docs/runbook.md`, section 9; each restore's incident record names the database it replaced), `(default)` among them after a restore; the point-in-time data goes with each database, but a backup outlives the database it was taken of (Google's backups page), so each backup is deleted by its name, or it stays until its 14 days have passed: `gcloud firestore backups list --location=asia-southeast1`, then `gcloud firestore backups delete --location=asia-southeast1 --backup=<backup id>` for each; the logs without waiting 30 days: the log bucket `crowdtrust-logs` that the `_Default` sink writes to (`gcloud logging buckets delete crowdtrust-logs --location=asia-southeast1`), and any older entries left in the global `_Default` bucket (`gcloud logging logs delete`). | | |
| 4 | Destroy every version of `audit-hmac-key` (`gcloud secrets delete audit-hmac-key`), then `chain-private-key`, `chain-rpc-url` and `factcheck-api-key`. | | |
| 5 | Delete the two Cloud Run services (`gcloud run services delete crowdtrust-api --region asia-southeast1`, then `crowdtrust-jobs`), the images in Artifact Registry, the model bucket and the scheduler jobs; delete the services' two accounts, `crowdtrust-api` and `crowdtrust-jobs` (`gcloud iam service-accounts delete <account>@<project id>.iam.gserviceaccount.com`), with the scheduler's, the deployer's and the previews'; remove the workload identity pool (`infra/03-github.sh` made it) so GitHub has no identity in the project; close billing. | | |

## Rehearsal

Appendix C.8: the list is rehearsed once in a throwaway project, never in production. Create the throwaway project in the Firebase console and link billing to it, as for the real one. Copy `config/prod.env` to a file outside the repository and put the throwaway project's id and number in it. Then, in a shell opened for the rehearsal and closed after it, point both the scripts and every `gcloud` command typed by hand at the throwaway project:

```bash
export CROWDTRUST_ENV_FILE=~/crowdtrust-rehearsal.env
export CLOUDSDK_CORE_PROJECT=<the throwaway project's id>
gcloud config list --format 'value(core.project)'   # must print the throwaway project's id
infra/01-project.sh
infra/02-secrets.sh
infra/05-test-accounts.sh accounts <email of the verified one> <email of the unverified one>
```

`infra/config.py` and every `infra/` script then read that file in place of `config/prod.env`, which stays as it is. The commands of steps 2 to 5 above name no project: they act on the project `gcloud` points at, which is why `CLOUDSDK_CORE_PROJECT` is set first and checked. Go through steps 2 to 5 in that same shell, each confirmed as it would be, delete the project at the end, and close the shell. CD deploys only production, so the two Cloud Run services and the scheduler's jobs of steps 2 and 5 are absent there unless they are deployed by hand.

The repository stays private and holds no data. The contract and its events on Sepolia remain, public and no longer attributable to any post.
