# 0003 — Shared front-end code

- Status: accepted
- Date: 2026-10-31
- Decided by: Extension and Backend Lead

## Context

The extension and the website show the same result panel, call the same API and use the same accounts (FR-CL-4). Decision 0001 gives each part its own top-level folder and has none for code that both front ends use. CI runs `npm ci`, `lint`, `test` and `build` inside `extension/` and `web/` separately.

## Options

| Option | Pros | Cons |
|---|---|---|
| A. Top-level `shared/`, imported through a path alias | Neither app depends on the other; one copy of the panel, API client and sign-in flow | A new top-level folder |
| B. Inside `web/src/shared/`, imported by the extension | No new folder | The extension depends on the website's package |
| C. npm workspaces at the root | Standard tooling | Moves the lockfile to the root and breaks the per-folder `npm ci` in CI |

## Decision

A. `shared/` holds the UI package (`shared/ui/`, Pass 7.3), the result panel, the API client, the sign-in flow and the mock API. It has no `package.json` and no dependencies; anything that needs a package, such as the Firebase adapter, stays in the app that uses it.

## Consequences

- `extension/` and `web/` map `@shared` and `@ui` to `shared/` in their TypeScript and Vite settings, and type-check it in `npm run lint`.
- Shared unit tests run in `web`'s `npm run test`.
- The UI package lives in `shared/ui/`, not under `docs/`. Design changes replace files there.
