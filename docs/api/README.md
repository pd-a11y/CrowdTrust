# API contract

`openapi.yaml` is API v1: eight public paths for the extension and the web version, and three internal routes that only Cloud Scheduler calls. It is the contract, agreed in milestone 002.

- Change this file first, then the code (NFR-MT-1), in a reviewed pull request.
- Check it before you commit: `pip install openapi-spec-validator`, then `openapi-spec-validator docs/api/openapi.yaml`.
- The decisions behind it are in `docs/decisions/0002-platform-inputs-audit-trail.md`.

## Changes

- v1.1 (31 Oct 2026): `low_weight_reason` gains `no_votes`; `Post.first_checked_at`; `HistoryEntry.recorded_at`; `VoteRecord` carries `author_handle` and `text`; `GET /needs-votes` (FR-OP-2). From the front-end plan, `shared/IMPLEMENTATION_PLAN.md` gaps G1–G4 and G9.
- v1.2 (1 Nov 2026): `VoteRecord` carries the post's current `trust_index` and `band`, for Your votes (UI Pass 7.4, 19c and 26).
