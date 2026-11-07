# docs/

- `api/` — the API contract (`openapi.yaml`). Change the contract first, then the code.
- `decisions/` — one short record per decision, with the options and their trade-offs. Start from `0000-template.md`.
- `baseline/` — the QTrust baseline reproduction: method, timing and accuracy results.
- `setup/` — how to connect real services: `firebase.md` for sign-in, `deployment.md` for the Google Cloud project, CD and the first release.
- `chain/` — the `CrowdTrustAudit` contract's artifact and how the audit trail is checked and deployed.
- `runbook.md` — operating the service: who is on call, maintenance mode, rollback, key rotation, incidents.
- `decommissioning.md` — the checklist for the end of the project, in the order the privacy requirements fix.
