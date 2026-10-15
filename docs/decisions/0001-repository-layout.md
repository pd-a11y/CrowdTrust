# 0001 — Repository layout and hygiene rules

- Status: accepted
- Date: 2026-10-14
- Decided by: Extension and Backend Lead, with the team

## Context

Five people build five modules in parallel against one API. QTrust shipped its Firebase admin key inside the extension folder, stored passwords in plain text, and kept datasets and model weights next to the source code.

## Decision

- One private repository (the supervisor confirmed on 15 Oct 2026 that the code stays private), with a top-level folder per module: `extension/`, `web/`, `backend/`, `ml/`, `factcheck/`, `crowd/`, `docs/`, `tests/`, plus `baseline/` for a cleaned, read-only QTrust snapshot.
- QTrust's Git history is not imported, only a cleaned snapshot. Every key that appeared in QTrust code counts as leaked and is replaced.
- Secrets live only in environment variables or GitHub Actions secrets. pre-commit and CI enforce this.
- Datasets and model weights stay out of Git. Download scripts, split ID lists and checksums go in.
- `main` is protected. Every change goes through a reviewed pull request with passing CI.

## Consequences

- A new machine needs the shared data and model download step before training or baseline runs.
- Branch protection on a private repository needs GitHub Pro or GitHub Team.
