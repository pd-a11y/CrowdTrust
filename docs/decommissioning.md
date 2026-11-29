# Decommissioning checklist

System design 4.1.9, at the end of the project (C-4). The order comes from two requirements: all personal data and author reputation are deleted (NFR-PR-5), and once the HMAC key is destroyed no record on the chain can be tied to a post again (NFR-PR-7). So: stop writes first, then delete the data, and destroy the key last, because the final daily root must be computed on complete data and the key must outlive every post ID. Each step is confirmed by two people (to be confirmed).

| # | Step | Done by | Confirmed by |
|---|---|---|---|
| 1 | The user testing and the final report's data collection are complete; the date is set. The website is replaced by a notice page (`firebase deploy --only hosting` with the notice in `web/dist`); the extension is unpublished from the Chrome Web Store. | | |
| 2 | The last daily root: `POST /internal/chain/daily` (trigger `crowdtrust-chain-daily` by hand in Cloud Scheduler, or `gcloud scheduler jobs run crowdtrust-chain-daily --location asia-southeast1`) and `POST /internal/chain/batch` until `RunSummary` reports nothing pending. Then pause the three jobs: `gcloud scheduler jobs pause <job> --location asia-southeast1` (or `infra/maintenance.sh on`, which also holds both services at 503, so nothing more is written). | | |
| 3 | Delete the personal data: every account in Firebase Authentication (console, or the Admin SDK); the whole Firestore database (table 4.4): `gcloud firestore databases delete --database='(default)'`; the backups and point-in-time data with it; the Cloud Logging `_Default` bucket's entries without waiting 30 days (`gcloud logging logs delete`). | | |
| 4 | Destroy every version of `audit-hmac-key` (`gcloud secrets delete audit-hmac-key`), then `chain-private-key`, `chain-rpc-url` and `factcheck-api-key`. | | |
| 5 | Delete the two Cloud Run services (`gcloud run services delete crowdtrust-api --region asia-southeast1`, then `crowdtrust-jobs`), the images in Artifact Registry, the model bucket and the scheduler jobs; delete the services' two accounts, `crowdtrust-api` and `crowdtrust-jobs` (`gcloud iam service-accounts delete <account>@<project id>.iam.gserviceaccount.com`), with the scheduler's, the deployer's and the previews'; remove the workload identity pool (`infra/03-github.sh` made it) so GitHub has no identity in the project; close billing. | | |

The repository stays private and holds no data. The contract and its events on Sepolia remain, public and no longer attributable to any post.
