# backend/ — Hosted scoring API, protected voting, score history (F8, F10, F11)

Owner: Extension and Backend Lead. Milestone 009 (2 Nov – 13 Dec 2026).

- **API.** `POST /checks`, `GET /checks/{check_id}`, `GET /posts/{post_id}`, `GET /posts/{post_id}/history`, `POST /posts/{post_id}/vote`, `GET /me`, `GET /me/votes`, `DELETE /me`. The contract is `docs/api/openapi.yaml`.
- **Protected voting.** The server verifies the Firebase ID token, allows one vote per post, caps the weight of new accounts and rate-limits by account and IP. IP addresses are deleted after 30 days. Exact vote counts and shares are returned only after the user votes or after voting closes; the server enforces this, not the client.
- **Score history.** Every change records the time, the cause, and the old and new values.
- **Start-up.** The model loads once when the service starts; repeat checks are served from the cache.
- **Accounts.** A deleted account's votes are kept anonymously so past scores still match the history.

Framework and hosting are open decisions, recorded in `docs/decisions/`.
