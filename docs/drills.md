# The drills before the user test

System design 4.3.4, 4.3.5 (readiness items 3 and 4) and table 4.12. Each drill is done by two people, on the production project, before the user test starts and while no participant uses the service. Each leaves a record in `docs/incidents/`, named `YYYY-MM-DD-drill-<what>.md` (`docs/incidents/README.md`): what was done, with times in Malaysian time, what was expected, what was seen. The two people who confirm the readiness item read that record.

None of this has been run: there was no project when it was written. What is marked "to confirm" is the documentation's reading, not something seen.

## The failure drill

4.3.4, readiness item 3: before the user test, on the tagged revision, a five-minute timeout is injected into each dependency, one at a time; the degradation of table 4.9 must appear, and the alert of table 4.10 that answers it must arrive within 15 minutes, on the email channels and the console's mobile app. This tests the alerts' path itself. First `infra/06-monitoring.sh user-test on`, so that the two alerts of the user test are on too.

**The tagged revision.** A revision deployed with `--no-traffic --tag <tag>` takes none of the service's traffic and is reached at its own address, `https://<tag>---<service>-<project number>.asia-southeast1.run.app`, as CD's smoke test reaches its revision. Its lines still reach the alerts: every log-based metric of `infra/monitoring.py` counts the service's lines by `resource.type="cloud_run_revision"`, and those that name a service do so by `service_name`, never by revision, so a tagged revision's lines count as the serving one's do (to confirm on the real project: one metric's chart during the drill). Cloud Run's own metrics, such as the 5xx share, count the tagged revision's answers with the service's.

One dependency at a time:

| Dependency (table 4.9) | Drillable | How the failure is brought about | What table 4.9 says must be seen | The alert within 15 minutes | Instead, in CI |
|---|---|---|---|---|---|
| Sepolia and the RPC provider | yes | A new version of the secret `chain-rpc-url` that names an address nothing answers on (an address of a private range, such as `http://10.255.255.1:8545`), then a revision of `crowdtrust-jobs` that reads it (`docs/runbook.md`, section 4). A check of a post made just before leaves an entry pending, so the runs have something to send. After five minutes, the real address as a new version again, and another revision. | The entries stay `Pending` in the history; the checks and the votes are not touched (the chain is off the waiting path, NFR-PF-6); the next batch after the drill sends them. | `CrowdTrust: external calls failing`, by `dependency` `chain` | `backend/tests/test_chain_runs.py`, `backend/tests/test_robustness.py` |
| X oEmbed | no | Reading posts through oEmbed on the live check path is a stretch goal (Section 1.5.2; FR-RG-1, a Should requirement), and the service runs without it: the reader is a stand-in that reads no address, so nothing can be made to time out. Should it be built, its address setting comes with it (C.4), and the drill is a tagged revision of `crowdtrust-api` whose oEmbed address answers nothing, with checks of links sent to its tag address. | Without page text, 422 `post_unreadable` with `reason` `unavailable`; with page text, a result read from it (`read_via` `page_text`). | `CrowdTrust: external calls failing`, by `dependency` `oembed`; `CrowdTrust: degraded checks above 20%` | `backend/tests/test_robustness.py`, the failure matrix |
| Fact Check Tools API | no | As oEmbed: the fact-check lookup on the live check path is a stretch goal (Section 1.5.2; FR-FC-1, a Should requirement), and its stand-in reads no address. Should it be built, with its address setting, the drill is a tagged revision whose fact-check address answers nothing. | The result has `searched` false, the score is the blended one, and the recheck is due the next day. | `CrowdTrust: external calls failing`, by `dependency` `fact_check_tools`; `CrowdTrust: degraded checks above 20%` | `backend/tests/test_robustness.py`, the failure matrix |
| Firebase Authentication | no | The service fetches Google's public keys from Google's fixed address and cannot be pointed elsewhere, and the design does not say how a timeout is injected into them on a deployed revision. | A route that needs a token answers 503; one where the token is optional answers as for a signed-out reader. | (none: not drilled) | `backend/tests/test_auth.py` (keys that cannot be fetched), `backend/tests/test_account_deletion.py` |
| Firestore | no | The service reaches Firestore through Google's client and cannot point it elsewhere, and the design does not say how a timeout is injected on a deployed revision. | Every route 503 with `retry_after` 1, no degradation. | (none: not drilled) | `backend/tests/test_store_timeout.py`, `backend/tests/test_robustness.py` |
| Cloud Run instances | no | Not a dependency a timeout is injected into; its limit of 3 instances is reached by the load test of 4.3.4, not by this drill. | Above the limit, Cloud Run's own 429; the panel shows "busy". | (the load test: `CrowdTrust: public service at 3 instances`, `CrowdTrust: requests refused for lack of an instance`) | `backend/tests/test_robustness.py` (a route that throws is 503) |
| The model (`ml/`), the word-level explanation, the relevance gate | no | Parts of the service's own process, not outside services: nothing on a deployed revision can be made to time out. The relevance gate on the live check path is a stretch goal (Section 1.5.2; FR-RG-4, FR-RG-5), and its stand-in passes every post. | 503 for a check whose model or gate fails; 503 for an explanation, the result unchanged. | (none: not drilled) | `backend/tests/test_robustness.py` (the gate and the model), `backend/tests/test_explanation.py` |
| x.com's page structure | no | Not a service a timeout is injected into: the failure is a change of X's markup, after which the content script finds neither the post's permalink nor its text, and no revision of the service can bring that about. | The request never reaches the back end; the panel stays at the paste box (state 01). It is recovered by a new release of the extension, which goes through the Chrome Web Store's review; the weekly canary of 4.3.6, which checks the recognition of posts on real pages, is not built yet. | (none: not drilled; on real pages, the failures the panel reports raise `CrowdTrust: clients failing to recognise posts`) | `extension/src/content/read.test.ts` (the permalink and the page text read from X's markup), `extension/tests/recognition.spec.ts` (a check that finds no post opens the paste box and is counted) |

**The chain's drill is on the serving revision, not a tagged one.** Cloud Scheduler calls the internal service's own address, which only the serving revision answers, and the internal service takes no calls from outside (`--ingress internal`), so a tagged revision of `crowdtrust-jobs` would never run. The chain is off the waiting path, so no reader is affected. The batch job runs every 15 minutes and a failed run writes one `external_failure`; the alert asks for more than 10 within 15 minutes, so within the five minutes of the drill the batch is run by hand, one run after the other, eleven times:

```bash
gcloud scheduler jobs run crowdtrust-chain-batch --location asia-southeast1
```

The chain's own alert, `CrowdTrust: chain entry pending over 2 hours`, cannot arrive within 15 minutes of a five-minute failure: it is not part of this drill. After the drill, add the real address as a new version of `chain-rpc-url`, deploy a revision of `crowdtrust-jobs` again, and destroy the drill's version (`gcloud secrets versions destroy <version> --secret=chain-rpc-url`).

The record, for each dependency drilled: the time the failure began and ended, what a check showed (the answer's fields), each alert's name and the time it arrived on each channel, and any alert that did not arrive. For the dependencies not drilled, the record names the CI tests above and their last run on `main`.

## The restore drill

4.3.5, readiness item 4: the daily backups and point-in-time recovery are on, and a restore is rehearsed once on a temporary database, with the scheduler's jobs paused in maintenance mode, a new contract deployed and the old one checked on its own (C.8). The drill follows `docs/runbook.md`, section 10, with two temporary databases, one for each of the script's two sources, both deleted afterwards. The services never move to either: moving them would make the restored database the one in use, and Firestore's free allowance stays with the first database made (section 10), so production stays on its database.

1. Maintenance on, as step 1: `infra/maintenance.sh on`. From here to step 7, merge nothing to `main`.
2. Both restores, as step 2, each into its own temporary database, with ids such as `drill-20261201-b` and `drill-20261201-m`. First a daily backup, which the script writes with `databases restore`:

   ```bash
   infra/restore.sh backups
   infra/restore.sh from-backup <backup> drill-20261201-b
   ```

   Then the database as it was at a minute, which the script writes with `databases clone`:

   ```bash
   infra/restore.sh to-minute <YYYY-MM-DDTHH:MM, UTC> drill-20261201-m
   ```

   For each, write down how long it took, what the script printed, whether the command returned before the database was written, and whether the check of the maintenance revision passed.
3. A copy of `config/prod.env` outside the repository with `FIRESTORE_DATABASE=drill-20261201-m`, for the steps that read the restored database.
4. A new contract, as step 5: `python chain/deploy.py`, with the address and the deployment block written in the drill's record only, not in `config/prod.env`, `docs/chain/README.md` or the root `README.md`.
5. The lost entries, as step 6, which also reads the restored database back, with the copy of step 3 as `--env`:

   ```bash
   read -rs CHAIN_RPC_URL && export CHAIN_RPC_URL
   python tools/lost_entries.py --env <the copy> --contract <the contract in use> --from-block <its deployment block> --since <YYYY-MM-DD>
   ```

6. A read at a past minute, through the preview of section 11, which reads and writes nothing (no `--yes`), with the copy of step 3 as `--env` and a post the restored database holds. The restored database's earliest version is its restore (`gcloud firestore databases describe --database=drill-20261201-m` shows `earliestVersionTime`). Once at a whole minute after it, which point-in-time recovery keeps:

   ```bash
   python tools/repair_from_pitr.py posts/<post id> --at <YYYY-MM-DDTHH:MM, UTC, after earliestVersionTime> --env <the copy>
   ```

   and once at a whole minute of the last 7 days from before it:

   ```bash
   python tools/repair_from_pitr.py posts/<post id> --at <YYYY-MM-DDTHH:MM, UTC, before earliestVersionTime> --env <the copy>
   ```

   Write down both answers: the first, the fields that differ between that minute and now, or none; the second, what the server answers for a minute it does not keep, as the tool prints it.
7. Maintenance off, as step 9: `infra/maintenance.sh off`. Then, with the routes open again, the contract in use checked on its own, as step 10 checks the old contract (4.2.5.4, C.8): one post, a finished day it holds, from its own deployment block (`docs/chain/README.md`):

   ```bash
   python tools/verify_audit.py --api https://<api> --rpc https://<sepolia node> --contract <the contract in use> --from-block <its deployment block> https://x.com/<user>/status/<id> --day <YYYY-MM-DD>
   ```

8. Both temporary databases deleted. A restore makes no backup schedule, so neither left a backup.

   ```bash
   gcloud firestore databases delete --database=drill-20261201-b
   gcloud firestore databases delete --database=drill-20261201-m
   ```

What it does not rehearse: steps 3, 4, 7 and 8 of section 10, whose pull request would move both services to the temporary database, and so the parts of step 10 that need the daily job on the restored database, the final list of the lost entries and the check of the new contract, on which the drill records nothing. The list of step 5 is the first one, which can hold more than the restore lost (`docs/chain/README.md`, "After a restore or a new signing key"). Nor does it try the deployment of the rules, the indexes and the TTL policies to a named database, which `docs/setup/deployment.md` ("Backups") lists: it comes only with the merge of step 8, whose CD step 4 deploys them to the database `config/prod.env` names and then moves both services to it. The record says so, and writes down the rest of what that list asks for: steps 2 and 6 above.

The record: the source and the moment restored to of each database, the times of steps 1 to 8, the new contract, the lost entries step 5 printed, the two answers of step 6, the check of the contract in use in step 7, and anything that differed from section 10.

## The decommissioning rehearsal

Table 4.12 (NFR-PR-5, NFR-PR-7): the decommissioning list is rehearsed once in a throwaway project, never in production. `docs/decommissioning.md`, "Rehearsal", says how. The record: each step's time and its two confirmers, the commands that failed or differed, and that once the database and its backups were deleted, no remaining data mapped a post ID to a pseudonym (`gcloud firestore databases list` and `gcloud firestore backups list --location=asia-southeast1` list none).

## NFR-PF-5: instance starts during the user test

Table 4.12: during the user test the public service keeps one instance (`CLOUD_RUN_MIN_INSTANCES=1`, which `tools/readiness.py` checks before it starts), and its instance starts are no more than the deployments plus one. It is measured once the user test has ended, over its whole period, with two numbers:

1. The instance starts of `crowdtrust-api` in the period: Cloud Run's metric `run.googleapis.com/container/startup_latencies` (beta, a distribution with one value for each instance started), whose count over the period is the number of starts. In Metrics Explorer, as PromQL (to confirm on the real project: the metric's name in PromQL and that its count is the starts):

   ```
   sum(increase(run_googleapis_com:container_startup_latencies_count{monitored_resource="cloud_run_revision",service_name="crowdtrust-api"}[<the period, such as 14d>]))
   ```

2. The revisions of `crowdtrust-api` created in the period, each a deployment: those of CD and those of `infra/maintenance.sh`, which makes a revision each time it switches.

   ```bash
   gcloud run revisions list --service crowdtrust-api --region asia-southeast1 --format 'value(metadata.name, metadata.creationTimestamp)'
   ```

The rule: the starts are no more than the revisions created in the period plus one. More starts mean the instance was replaced between deployments (a crash, or the platform moving it, table 4.9); the logs of those times say which. The record: the period, both numbers, both commands' output, and the verdict.
