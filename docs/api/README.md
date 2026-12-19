# API contract

`openapi.yaml` is API v1: thirteen public paths for the extension and the web version, a health check, and three internal routes that only Cloud Scheduler calls. It is the contract between the modules; the version number is in the file.

- Change this file first, then the code (NFR-MT-1), in a reviewed pull request. Tell the leads whose modules use the changed endpoints.
- Check it before you commit: `pip install openapi-spec-validator`, then `openapi-spec-validator docs/api/openapi.yaml`.
- After a change, regenerate the front-end types with `npm run api:types` in `web/`; the backend's contract tests validate every response against the schemas.
