# docs/

- `api/` — the API contract (`openapi.yaml`). Change the contract first, then the code.
- `decisions/` — one short record per decision, with the options and their trade-offs. Start from `0000-template.md`.
- `baseline/` — the QTrust baseline reproduction: method, timing and accuracy results.
- `setup/` — how to connect real services: `README.md` is the whole order on one page, with the console's pages and what to see on each; `firebase.md` for sign-in, `deployment.md` for the Google Cloud project, CD and the first release, `model.md` for handing over the machine score and releasing a model.
- `chain/` — the `CrowdTrustAudit` contract's artifact and how the audit trail is checked and deployed.
- `troubleshooting.md` — one page to find what is wrong: in which place, what to look at there, which folder to open.
- `runbook.md` — operating the service, the nine things of system design 4.2.5 (on call, maintenance mode, rollback, key rotation, incidents, a correction, a personal-data breach, voiding, a removal), then the database's restore and repair.
- `incidents/` — one record per incident, operation and drill: `incidents/README.md` says how it is named and what it holds.
- `readiness.md` — the readiness list of the user test (4.3.5).
- `drills.md` — the failure drill, the restore drill, the decommissioning rehearsal and the measure of instance starts, before and during the user test.
- `decommissioning.md` — the checklist for the end of the project, in the order the privacy requirements fix.
