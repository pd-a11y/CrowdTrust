# web/ — Web version (F2)

Paste a link or text to get a score, on a desktop or phone browser. Covers posts from WhatsApp, Facebook and TikTok as pasted text or links. Rebuilt from the QTrust website; reuses the extension's side-panel components (`shared/`) and the same API and accounts.

## Pages

| File | Page |
|---|---|
| `index.html` | Home: the paste box and an example result |
| `result.html` | A post's result; `?post=<id>` reloads a stored result |
| `how-it-works.html` | How the score works, its limits, the record on Ethereum and your data |
| `needs-votes.html` | Uncertain posts with few votes, for signed-in users (F14) |
| `account.html` | The signed-in user's account, votes and deletion |
| `new-password.html` | Where the password-reset and email-verification links land |

`harness.html` renders one panel state from the fixtures; it is for development and tests only and is not in the production build.

## Run it

Node.js 22. From this folder:

```bash
npm ci
npm run mock      # the mock API on http://localhost:4010, with fake sign-in
npx vite          # the site on http://localhost:5173
```

Without a `.env`, development builds use the mock and the fake sign-in. Real sign-in and the real backend are set up in `docs/setup/firebase.md` and `backend/README.md`.

```bash
npm run lint      # tsc, eslint, including shared/
npm run test      # vitest: unit, contract and markup-parity tests, including shared/
npm run test:e2e  # playwright: screenshots against the reference screens, axe, keyboard
npm run build     # production build; fails if the output still holds mock or fake sign-in code
```

A production build needs `VITE_API_BASE_URL` and `VITE_WEB_BASE_URL` to be `https://` (NFR-SC-4).
