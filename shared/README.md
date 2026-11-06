# shared/ — Code used by both front ends

The extension and the website show the same result panel, call the same API and use the same accounts. This folder holds that code once.

- `ui/` — the CrowdTrust UI package: tokens, components, `js/ct.js`, assets and the reference screens. Start with `ui/README.md`.
- `src/` — the result panel, the API client and the sign-in flow, used by `extension/` and `web/`.
- `mock/` — a mock of `docs/api/openapi.yaml` with fixtures from the package's sample data.
- `vite/` — Vite settings both apps share, and the check that a production build holds no test-only code.

## How it is wired

- No `package.json` here: the apps compile this code with their own dependencies. Anything that needs a package, such as the Firebase adapter, lives in the app that uses it; shared code talks to it through an interface (`src/auth/port.ts`).
- Both apps map `@shared` to `src/` and `@ui` to `ui/` in their TypeScript and Vite settings, and type-check this folder in `npm run lint`.
- Shared unit tests (`src/**/*.test.ts`) run in `web`'s `npm run test`.
- `src/api/schema.d.ts` is generated from the contract with `npm run api:types` in `web/`. Regenerate it after any change to `openapi.yaml`; a test fails if it is stale.

## `src/`

| Folder | Contents |
|---|---|
| `api/` | The API client, polling, errors and the generated types. `types.ts` also names the three API v1.3 values the Pass 7.6 screens show (`reasons_status`, `fact_check.searched`, the `unavailable` reason), read when present until the contract carries them |
| `auth/` | `AuthPort`, the vote flow (sheets, consent, pending vote, the Menu, Report a problem), the Firebase adapter's shared half and the fake sign-in used by tests and the mock |
| `feedback.ts` | Where Was this explanation helpful? (FR-CL-7) and Report a problem (FR-CL-8) go: a port, with an implementation that keeps the answers on the device until the v1.3 routes exist |
| `model/` | Input parsing and the copy rules computed on the client: band lines, the calibration note, signed values, dates |
| `ui/` | `h()` (creates nodes and sets `textContent`, never `innerHTML` with data), icons, parts, sheets |
| `panel/` | The result panel's controller and views, used by the side panel and the website |
| `styles/fixes.css` | Additions to the UI package: sheets as native `<dialog>`, and the interaction details beyond it (sheet motion, hover and press transitions, busy controls), none of which change a screen at rest |
| `test/` | Markup parity with the screen files, and the states each fixture renders |

The markup the panel renders is compared one-to-one with the screen files in `ui/screens/`. The differences the app makes on purpose are listed in `src/test/parity.ts`: landmark fixes, sheets as `<dialog>`, and demo-only attributes removed.

## `mock/`

`node shared/mock/server.ts` (or `npm run mock` in `web/`) serves the paths in `openapi.yaml` on `http://localhost:4010`, validates each request against the spec and answers 400 as the real API would. `GET /__mock/scenario?name=<state>` picks a fixture set; this route exists only in the mock. `normal`, `busy`, `rate_limited` and `after_fact_check` are the main ones; `reasons_pending` and `not_searched` play the v1.3 states (09b, then 09; 12b). With `VITE_AUTH_MODE=fake` (the default outside production) the apps sign in a sample user and send `mock-token-…` tokens, which the mock accepts.
