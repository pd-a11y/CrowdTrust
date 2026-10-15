# tests/ — Tests that span modules

Owner: Coordinator and Test Lead (`perf/`: Extension and Backend Lead).

- `e2e/` — end-to-end tests through the API and the interface
- `contract/` — API responses checked against `docs/api/openapi.yaml`
- `perf/` — timing harness; the same posts and client time both QTrust and CrowdTrust
- `security/` — votes without a valid token are rejected, clients hold no admin key or password, rate limits hold
- `repo/` — tests for the repository hygiene check

Unit tests live inside each module. Tests that need TensorFlow, network access or large data are marked `@pytest.mark.slow` and skipped in CI.
