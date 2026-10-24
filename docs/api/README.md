# API contract

`openapi.yaml` is API v1: seven public paths for the extension and the web version, and three internal routes that only Cloud Scheduler calls. It is the contract, agreed in milestone 002.

- Change this file first, then the code (NFR-MT-1), in a reviewed pull request.
- Check it before you commit: `pip install openapi-spec-validator`, then `openapi-spec-validator docs/api/openapi.yaml`.
- The decisions behind it are in `docs/decisions/0002-platform-inputs-audit-trail.md`.
