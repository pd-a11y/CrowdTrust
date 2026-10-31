# shared/ — Code used by both front ends

Owner: Extension and Backend Lead. Decision record 0003.

- `ui/` — the CrowdTrust UI package, Pass 7.3, as delivered: tokens, components, `js/ct.js`, assets and the reference screens. Start with `ui/README.md`.
- `src/` — the result panel, the API client and the sign-in flow, used by `extension/` and `web/`.
- `mock/` — a mock of `docs/api/openapi.yaml` with fixtures from the package's sample data.

No `package.json` here: the apps compile this code with their own dependencies. The plan is `IMPLEMENTATION_PLAN.md`.
