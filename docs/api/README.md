# API contract

`openapi.yaml` is API v1: seven public paths for the extension and the web version, and three internal routes that only Cloud Scheduler calls. It is a draft until all leads agree on it in milestone 002 (by 1 Nov 2026). From then on it is the contract.

- Change this file first, then the code (NFR-MT-1), in a reviewed pull request.
- Check it before you commit: `pip install openapi-spec-validator`, then `openapi-spec-validator docs/api/openapi.yaml`.
- The decisions behind it are in `docs/decisions/0002-platform-inputs-audit-trail.md`.
