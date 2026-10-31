# Front-end implementation plan: side panel and website

- Status: accepted (decisions in section 7)
- Date: 2026-10-31
- Scope: `extension/` (F1) and `web/` (F2; F14 last, if time allows), milestone 012
- Sources: `shared/ui/` (the Pass 7.3 package), `docs/api/openapi.yaml` (API v1), decisions 0001 and 0002, and the
  front-end requirements (FR-CL-1–6, FR-RG-5–6, FR-FC-6, FR-MS-5–6, FR-VT-1, FR-VT-5–7, FR-HS-2, FR-HS-8, FR-OP-2,
  NFR-UX-1, NFR-CP-1–2, NFR-SC-1, NFR-SC-2, NFR-SC-4)

The package is the design and the API is the contract. This plan does not change either one. Where they don't meet,
section 3.2 lists the gap and a proposed answer; nothing in the code fills a gap by inventing an API field.

The decisions taken on 31 Oct 2026 are in section 7.

---

## 1. Stack

### 1.1 Options

| | A. Plain HTML and CSS, TypeScript, a small DOM helper (recommended) | B. Preact + htm | C. Lit | D. WXT or CRXJS for the extension |
|---|---|---|---|---|
| Markup parity with the package | Exact: the code writes the same elements and classes, and a test compares them with the screen files | Exact markup is possible, but JSX attributes (`class`/`className`, `for`) need care | Shadow DOM breaks the package's global `ct-` CSS unless turned off in every component | Same as A or B; this only changes the build |
| Runtime dependencies | None (plus Firebase Auth) | 2 (preact, htm), about 5 KB | 1, about 6 KB | 0 at run time; a framework at build time |
| State and re-rendering | Written by hand: one small store and one render function per state | Components and hooks | Reactive properties | n/a |
| Risk | More code for focus handling and partial re-renders | Virtual DOM diffing can move focus during re-renders | Fights the package's CSS | Generated manifest and HMR magic; another tool to learn and upgrade |

**Decided: A.** The package is plain HTML and CSS with a vanilla `ct.js`, and the brief is "same markup, same
words, same focus order". A typed `h(tag, attrs, ...children)` helper that only creates nodes and sets `textContent`
(never `innerHTML` with data) keeps the output one-to-one with the screen files and rules out injected markup from post
text. The panel has about 30 states but only a dozen parts, so a framework would save little. If PR 5 shows that hand-written
re-rendering is getting hard to follow, switching to B is cheap because the parts already exist as functions.

### 1.2 Build tool

**Vite** for both packages, with TypeScript checked by `tsc --noEmit`.

- Website: Vite's multi-page build (one HTML entry per page), dev server with hot reload, static output that any host can serve.
- Extension: one Vite build for the side panel page and the service worker (an ES module, `"type": "module"` in the
  manifest), and a second small Vite build in `lib`/IIFE mode for the content script, because Chrome loads content scripts
  as classic scripts. `npm run build` runs both and copies `manifest.json` and the icons into `extension/dist/`.
- Not chosen: esbuild alone (no HTML entries or dev server); webpack (more configuration for the same result); WXT or CRXJS
  (see D above).

### 1.3 Dependencies, and why each one is needed

Runtime (shipped):

| Package | Why |
|---|---|
| `firebase` (only `firebase/app` and `firebase/auth`; `firebase/auth/web-extension` in the extension) | Firebase Authentication is kept from QTrust (C-7). The ID token it issues is what the API checks (FR-VT-1, NFR-SC-1). Tree-shaken to Auth only. |

Development only:

| Package | Why |
|---|---|
| `typescript` | Types for the API and the states, `tsc --noEmit` in `lint` |
| `vite` | Build and dev server (1.2) |
| `vitest`, `jsdom` | Unit tests and DOM rendering tests without a browser |
| `eslint`, `@eslint/js`, `typescript-eslint` | `npm run lint`, which CI calls |
| `@playwright/test` | Screenshots next to the package screens, keyboard and extension tests. The version matches the Chromium already used in CI and here. |
| `@axe-core/playwright` | axe checks in a real browser (contrast needs a real renderer; jsdom can't do it) |
| `openapi-typescript` | Generates the TypeScript types from `docs/api/openapi.yaml`, so the client can't use a field the API doesn't define (NFR-MT-1). The generated file is committed; a test fails if it is stale. |
| `ajv`, `ajv-formats`, `yaml` | Validate every mock response and every request the client sends against the spec's schemas (OpenAPI 3.1 uses JSON Schema 2020-12) |
| `@types/chrome` | Types for the extension APIs (extension only) |

No CSS framework, router, state library, date library or icon font. Prism is not a dependency (see 5.1).

### 1.4 How the package files are used

- `tokens.css`, `components.css`, `js/ct.js`, the fonts and the icons are imported from `shared/ui/` directly
  (a Vite alias `@ui`), so there is one copy and the package stays as it is. The package lives in the front-end folder,
  not under `docs/`. Vite bundles the fonts that `tokens.css` points to.
- `ct.js` is imported once as a side-effect module; it sets `window.CT`. A `ct.d.ts` types `CT.glide` and `CT.progress`.
  Its own on-load `init()` is harmless: it finds nothing until a result renders, and after each render the code calls
  `CT.glide(strip)` as the README says.
- Icons are the package's SVGs imported as text (`?raw`); these are trusted build-time strings, the only markup not built
  through `h()`.
- `class="ct-preview"` is not used, and `data-ct-demo-focus` (15) is not reproduced: the real outline comes from `:focus-visible`.
- The two known gaps (section 3.3) are fixed in our markup and in one small override file, `shared/src/styles/fixes.css`,
  never by editing the package.

---

## 2. Where shared code lives

### 2.1 Options

| Option | Pros | Cons |
|---|---|---|
| A. A new top-level `shared/` folder, imported by `extension/` and `web/` through a path alias (recommended) | Neither app depends on the other; one result panel, one API client, one sign-in flow; matches how 0001 gives each part its own folder | A new top-level folder, so it needs decision record 0003 |
| B. Shared code inside `web/src/shared/`, imported by the extension as `../web/src/shared` | No new folder | The extension depends on the website's package; changes to the web app can break the extension build |
| C. npm workspaces at the repository root | Standard monorepo tooling | CI runs `npm ci` inside `extension/` and `web/`; a root workspace moves the lockfile to the root and breaks that, so CI would need changing |

**Decided: A**, with decision record `docs/decisions/0003-shared-front-end-code.md` in PR 1.

### 2.2 How `shared/` works within the current CI

- `shared/` has **no `package.json` and no dependencies of its own**. It is plain TypeScript and DOM code. Anything that
  needs a package lives in the app: for example the Firebase adapter, because the extension must import
  `firebase/auth/web-extension` and the website `firebase/auth`. Shared code talks to it through an interface (`AuthPort`).
- Both apps map `@shared/*` to `../shared/src/*` in `tsconfig.json` and `vite.config.ts`. Their `tsconfig` includes
  `../shared/src`, so `npm run lint` in either package type-checks the shared code.
- Shared unit tests (`shared/src/**/*.test.ts`) run in `web`'s `npm run test` (Vitest with `globals: true`, so test files
  don't import `vitest` from a folder without `node_modules`). The extension runs only its own tests, so a shared test
  runs once.
- CI already runs both packages, so no CI change is needed for this layout.

### 2.3 Layout

```text
shared/
  README.md, IMPLEMENTATION_PLAN.md
  ui/             the Pass 7.3 package as delivered: tokens, components, ct.js, assets, reference screens
  src/
    api/          schema.d.ts (generated), client.ts, errors.ts, poll.ts
    auth/         port.ts (AuthPort), flow.ts (pending vote, consent, sheet sequence), fake.ts (tests and mock mode only)
    model/        state.ts (Result → state), format.ts (dates, signed numbers, calibration line), reasons.ts (bar widths)
    ui/           h.ts, icons.ts, verdict.ts, strip.ts, reasons.ts, factcheck.ts, act.ts, ledger.ts, history.ts,
                  message.ts, progress.ts, paste.ts, sheet.ts, account.ts, post-header.ts
    panel/        panel.ts: the result panel, used by the side panel and by the website's result page
  styles/fixes.css
  mock/           server.mjs, fixtures/*.json (one per state, from the package's sample data)
  test/           parity.ts (DOM comparison with the screen files), references.ts (reference screenshots)
extension/
  manifest.json, src/sidepanel/, src/background/, src/content/, src/auth/firebase-extension.ts, tests/
web/
  index.html, result.html, how-it-works.html, needs-votes.html, src/pages/, src/auth/firebase-web.ts, tests/
```

### 2.4 Configuration (NFR-SC-2, NFR-SC-4)

- Read by Vite from the root `.env` (`envDir: '..'`), never committed. New names are added, empty, to `.env.example` in PR 2:

  ```text
  # --- Front end (extension and web), public client config ---------------------
  VITE_API_BASE_URL=            # http://localhost:4010 for the mock; https:// for any build that leaves this machine
  VITE_FIREBASE_API_KEY=
  VITE_FIREBASE_AUTH_DOMAIN=
  VITE_FIREBASE_PROJECT_ID=
  VITE_FIREBASE_APP_ID=
  VITE_GOOGLE_OAUTH_CLIENT_ID=  # extension only: a Web OAuth client with the chromiumapp.org redirect, for launchWebAuthFlow
  VITE_EXTENSION_PUBLIC_KEY=    # extension only: the manifest "key" (a public key) that keeps the extension ID stable
  VITE_AUTH_MODE=               # "fake" in tests and with the mock; empty means Firebase
  ```

- The Firebase web config is public client configuration, but the hygiene check rejects Google API keys in the repository,
  so it only ever comes from these variables. `dist/` is already in `.gitignore`.
- A production build (`vite build --mode production`) fails if `VITE_API_BASE_URL` isn't `https://`. Only
  `http://localhost` is allowed in development and tests. The extension's CSP and `host_permissions` list only the API origin.
- The fake auth adapter and the mock are compiled out of production builds (`import.meta.env.MODE` checks), and a
  test checks that `dist/` contains neither.
- No password, admin key, service-account file, database URL or API key is in the code, the fixtures or the extension.

---

## 3. Screen states and the API

### 3.1 Every state, the call that produces it, and the fields it shows

`R` is a `Result`, `C` a `Check`, `H` a `History`, `E` an `Error`. "Token" means the Firebase ID token is sent as
`Authorization: Bearer`. Copy rules that the package defines (band words, calibration line, bar widths) are in 3.4.

| State | Produced by | Fields shown, and where they come from |
|---|---|---|
| 01 No post selected | No call. Toolbar clicked on a page that isn't an X post, or New check | None. Paste box (accessible name fixed, 3.3) |
| 02 Right-click (illustration) | Context menu item "Check with CrowdTrust" on x.com or twitter.com → `POST /checks {url, page_text}` | Not a rendered state; the panel opens straight into 03 |
| 03 Checking, first seconds | `POST /checks` in flight. On `202`, poll `GET /checks/{check_id}` | Post header from the page the user is on (handle, date, text read by the content script, display only) or the pasted text. `C.progress.typical_seconds` → `CT.progress({typical})` when a 202 gives it; 10 s otherwise. `stage` isn't shown (the design has no steps) |
| 04 Couldn't read the post | `422 post_unreadable` | `E.reason`: `private` and `deleted` both show "It may be private or deleted."; `unsupported_link` has no copy (gap G13). The box keeps what was pasted |
| 05 No checkable claim | `200`, `R.gate.status` is `no_claim` or `not_english` | `R.post` (header), `R.gate.reason` (the body line, a server sentence). Check anyway → `POST /checks` again with `override_gate: true` |
| 06 Scoring | Same as 03 after 3 s | Hint "Usually about 10 seconds" from `ct.js` |
| 07 Fact-check applies | `200`, `R.score.basis = fact_check`, `R.fact_check.applies = true` | `score.trust_index`, `score.band`; `fact_check.rating_text`, `publisher_name`, `review_url` (Read the fact-check, FR-FC-6), `review_date`, `claim_text`; `score.blended_index` → "Without the fact-check, it would be 21 (Likely false)."; `crowd.cannot_vote_reason = verdict_published` → "Voting closed." |
| 07d How this score was built (07) | `R` and `GET /posts/{id}/history` | Starting point `reasons.baseline`; one row per `reasons.items[]` (name from `factor`, value `effect`, text `label`); Model score `machine.m`; Voters row text from `crowd.weight`, `real_share`, `n_eff`; Without the fact-check `blended_index`; Fact-check `trust_index`, `rating_text`, `publisher_name`, `review_date`; Recorded on Ethereum: newest `H.entries[]` with `chain_status = on_chain` → its `at` and `explorer_url` (gap G9) |
| 08 Related fact-check | `R.fact_check.found = true`, `applies = false` | Related card: `publisher_name`, `review_date`, `claim_text`, `rating_text` (gap G7: no link). Voters row: `crowd.weight_level`, no crowd item yet → "Shown after you vote". Status: `fact_check.next_recheck_at` set → "No fact-check yet. Rechecked daily." Vote buttons: `crowd.can_vote`, or `cannot_vote_reason = signed_out` |
| 09 Mostly machine | `R` before any votes | As 08 without the card. Voters "no votes yet, 0" (gap G1) |
| 10 Crowd has a say | `crowd.weight_level = medium` | Voters "medium weight", "Shown after you vote" |
| 11 Pasted text | `R.post.source = text`, `read_via = pasted` | Header "Pasted text" and a date (gap G2); no source row (`machine.s` is null); Voters as 09 (G1) |
| 11d How this score was built (11) | `R` and `H` | Author's record "none" when `machine.author` is null; Fact-check "none yet" with `fact_check.recheck_until` → "Rechecked daily until 12 Nov 2026."; record as 07d |
| 12 Waiting for a fact-check, signed in | `GET /posts/{id}` with token | Same fields as 08 and 09; `crowd.can_vote = true` |
| 13 Score changed since last view | Extension only. `R.score.trust_index` differs from the last score in `chrome.storage.local` → `GET /posts/{id}/history` | "Changed from {stored} on {newest entry `at`}: {cause}." Copy exists only for `fact_check` (gap G10). `crowd.user_vote` → "You voted Real." |
| 14 Vote, signed out | Fake or Real tapped, no user. No call | The chosen vote is held in memory (not sent) and named in the sheet |
| 14b Privacy notice | After Google or Use email, if this browser has no recorded agreement. No call | Static copy (gap G11) |
| 14c Sign up with email | Firebase `createUserWithEmailAndPassword`, then `sendEmailVerification` | No CrowdTrust call. "Sign in" for an existing account has no screen (gap G12) |
| 14d Verify email | Firebase user not verified | Email from Firebase. I've verified it → `user.reload()`, `getIdToken(true)`, then `POST /posts/{id}/vote` with the held vote. Resend → `sendEmailVerification`. Also shown for `403 email_not_verified` and `cannot_vote_reason = email_not_verified` |
| 14e Sign-in failed | Google sign-in error other than a cancel | No call. Try again, Use email |
| 14e2 Sign-in cancelled | The Google window was closed (`chrome.identity` "did not approve", or `auth/popup-closed-by-user` on the web) | Status line only |
| 15 Vote, signed in | `GET /posts/{id}` with token, `crowd.can_vote = true`, `user_vote = null` | As 12 |
| 16 Voted | `POST /posts/{id}/vote` with token → `VoteResult` | `score`, `reasons` (now with the crowd item), `crowd.weight` → "7% weight"; "New accounts carry less weight." from `GET /me` `is_new_account` |
| 16d How this score was built (16) | `VoteResult` (or `GET /posts/{id}` with token) and `H` | Voters "7% weight: 90% Real from about 3 weighted votes." from `weight`, `real_share`, `n_eff`; `fact_check.recheck_until` |
| 17 Can't vote | `429 rate_limited` on the vote, or `cannot_vote_reason = rate_limited` | "Too many votes. Try again later." |
| 18 Score history | `GET /posts/{id}/history`, no sign-in (FR-HS-2) | Per entry: `at` (date), `before`/`after` ("From 51 to 10"; only `after` when `before` is null), `cause` (`first_check` First checked, `votes` Voters, `fact_check` Fact-check published), `chain_status` (On chain with `explorer_url` as View record, or Pending; FR-HS-8) |
| 19 Account | `GET /me` with token | `email`; "Signed in with email/Google" from the Firebase user's provider (not an API field). Your votes → `GET /me/votes` (gap G4). How your vote is weighted and Privacy → How it works on the website (gap G5) |
| 19b Delete account | `DELETE /me` with token → `204` → Firebase `signOut()` | Static copy. Where the panel goes after deleting isn't drawn: 01 (gap G6) |
| 20 Service busy | `503 service_unavailable`, or the network failed | Box keeps the text; `E.retry_after` isn't shown (the copy says "in a moment") |
| 20b Rate-limited | `429 rate_limited` on `POST /checks` | As 20 |
| 21 Home | No call until Check. Example result: gap G14 | Check → `POST /checks {url}` or `{text}`, then the result page |
| 22 Result page | `POST /checks`; on reload or a shared link `GET /posts/{id}` (`?post=` in the URL) | Same fields as 08–12 in the website layout. Check another post → 21 |
| 23 How it works | Static | Chart is illustrative (as drawn); fixed to fit at 360 px (3.3) |
| 24 Needs votes | No endpoint (gap G3) | Built last, after an API change |

Not drawn but needed by a requirement: the list of your votes (FR-VT-6, gap G4), and the website's sign-in, account,
details and history views (gap G8).

### 3.2 Gaps

**Screens need something the API doesn't return**

| # | Gap | Screens | Proposed answer (an API change starts in `openapi.yaml`, NFR-MT-1) |
|---|---|---|---|
| G1 | Before the user votes, the API can't tell "no votes yet" from "few votes". `low_weight_reason` is only `few_votes` or `split_votes`, and the vote counts are null before voting (FR-VT-5) | 09, 11, 11d, 22 show "no votes yet" and 0 | Add `no_votes` to `low_weight_reason`. Until then, show "low weight" and "Shown after you vote", as 08 does. Never guess from other fields |
| G2 | Pasted text has no `posted_at`, but 11 and 22 show a date (13 Oct 2026, the day it was first checked) | 11, 22 | Add `first_checked_at` to `Post` or `Score`. Until then, the oldest `History` entry's `at` (one extra call) |
| G3 | No endpoint lists posts that need votes | 24 (FR-OP-2) | `GET /posts/needs-votes` (signed in) returning `post_id`, `author_handle`, `text`, `trust_index`, `band`: uncertain posts (30–69) with few votes, fewest first, no fact-check published |
| G4 | `VoteRecord` has only `post_id`, `vote` and `cast_at`: no text or handle to show in a list, and the list has no screen | Your votes (19) | A design for the list, and either `post_text`/`author_handle` on `VoteRecord` or one `GET /posts/{id}` per row (slow) |
| G5 | Nothing returns the calibration figures. The line "About 6 in 10 posts scored near 60 turned out true" needs the measured share | Every result | Interim: compute the line from the README rule (score rounded to the nearest 10, "About half" near 50); see 3.4. Later: `Score.calibration` from the ML reliability results |
| G6 | `DELETE /me` gives no signal for the screen after deleting | After 19b | Return to 01. Needs a design check |
| G9 | `HistoryEntry` has `at` (when the score changed) but not when it was recorded on chain. "Recorded on Ethereum on 13 Oct 2026" uses the change date | 07d, 11d, 16d | Accept (votes are recorded the same day, D6) or add `recorded_at` |
| G15 | During a website check of an X link the post isn't known yet, so 03's header (handle, date, text) has nothing to show | 03, 06 on the web | Show the link as the header text until the result arrives. Needs a design check |
| G16 | A `read_via = page_text` result has a null `author_handle`, but no screen shows a page-text result | Extension fallback (D3) | Show the handle the page showed? No: client text isn't trusted (D3). Use "Text from the page" in the handle place. Needs copy |

**The API returns something no screen shows** (displayed nowhere, on purpose or not yet)

`model_version`; `machine.c`, `machine.s`, `machine.website_rating`; `machine.author.reputation`, `true_count` and
`false_count` (07d shows the server's `label` sentence instead, FR-MS-6); `fact_check.claimant`, `publisher_site`,
`mapped_score` (07d shows the Trust Index), `next_recheck_at` (only its presence is used), `stance`;
`crowd.real_votes`, `fake_votes`; `HistoryEntry.tx_hash`; `Check.from_cache`, `Progress.stage`; `post.read_via` (G16);
`gate.overridden` (G17); `User.uid`, `reputation`, `display_name`, `photo_url`, `created_at`; `Error.message` (logs only,
by the spec); `Error.retry_after`. None of these needs a screen for the requirements, except `gate.overridden`.

**Design gaps** (no screen or copy; flagged, not designed here)

| # | Gap | Proposed answer |
|---|---|---|
| G7 | 08's related fact-check card has no link to the article, while FR-FC-6 asks to link to the original | Add "Read the fact-check" under the note (`review_url`), as 07 does. A copy change, so it needs your approval |
| G8 | Website: no sign-in, account, votes list, details (07d/11d/16d) or history (18) views are drawn | Reuse the panel markup inside the website's page column, and the sheets as `<dialog>`. Screens to be confirmed |
| G10 | 13's change line has copy only for a fact-check ("fact-check published"); a change from votes has none | Propose "Changed from 48 on 13 Oct 2026: votes." Needs copy |
| G11 | 14b must come before sign-up (FR-VT-7), but the API can't record that the user agreed, and the client can't tell a first Google sign-in from a returning one before it happens | Show 14b whenever this browser has no agreement recorded (`chrome.storage.local` or `localStorage`). A server-side consent record would need an API change |
| G12 | Sign-in with email for an existing account, and password reset, aren't drawn ("Already have an account? Sign in" goes nowhere) | Reuse 14c's sheet with the title "Sign in" and button "Sign in". Needs copy |
| G13 | No copy for `unsupported_link`, for text over 5,000 characters, for `400 invalid_request`, or for Cancel after 20 s | Propose: 04 with "This link can't be checked. Paste the text instead."; length checked before sending |
| G14 | The home page's Example result: live or fixed? | A configured example post ID read with `GET /posts/{id}`; hidden if the call fails |
| G17 | FR-RG-6: a result scored through Check anyway "is marked", but no screen shows the mark | Propose a status line in the act group: "Checked anyway. No checkable claim was found." Needs design |
| G18 | The panel's Menu button has no drawn menu | Propose: Account (or Sign in), How it works, Needs votes. Needs design |
| G19 | Footer links: Privacy (no privacy policy page exists yet) and Get the Chrome extension (no store URL yet) | Configuration values; placeholders until they exist |
| G20 | The source factor is named "Author's record" even when the effect comes from the website rating | Accept for now; the backend's `label` explains it |

**Accessibility findings in the package (axe, best practice, not WCAG failures; fixed in our markup with no visual change)**

| Screen | axe rule | Fix |
|---|---|---|
| 07d, 11d, 16d, 18 | `landmark-no-duplicate-banner`: the app bar and the post header are both `<header>` | Post header becomes `<section class="ct-post">` under an app bar: a named region, not a second banner (same class, same look) |
| 08 | `landmark-complementary-is-top-level`: the related card is an `<aside>` inside a section | `<div class="ct-factcheck ct-factcheck--related" role="group" aria-label="Related fact-check">` |
| 22 | `landmark-main-is-top-level`, `landmark-no-duplicate-main`: `<main class="ct-result">` inside `<main>` | Inner element becomes `<div class="ct-result">` |

Every other screen has 0 axe violations (WCAG 2.0–2.2 A/AA and best practice) at its drawn widths.

### 3.3 The two known gaps, fixed in code

1. **Paste box name (WCAG 2.5.3).** States 01, 04 and 20 (and 20b) get
   `<label class="ct-sr" for="paste">Paste a link to a post, or the text itself</label>`, the same words as the placeholder,
   as 21 has. In 04 the visible line "Paste the text instead" stays as it is.
2. **How it works at 360 px (NFR-CP-2).** Measured: the page scrolls sideways by 26 px at 360 px and by 66 px at 320 px.
   There are two causes, not one. The visually hidden data table is 371 px wide, because `.ct-sr`'s `width: 1px` doesn't
   apply to a table. The narrow chart is drawn at a fixed 358 px. The fix:
   - wrap the table in `<div class="ct-sr">` and keep the `<table>` itself unstyled (`display: block` on the table would
     drop its table semantics in Safari and VoiceOver);
   - in `fixes.css`, `.ct-chart .ct-chart__svg--narrow { width: 100%; max-width: 358px; height: auto; }`.

   Tested on the package page: no sideways scroll at 320, 360 and 390 px, and the page height stays 3416 px at 390 px and
   2727 px at 1280 px, as the README measures. At 360 px the chart is scaled to 92%, so its 13 px tick labels render at
   about 12 px. The text alternative and the data table are unchanged. If you'd rather keep 13 px, the other answer is a
   second narrow drawing at 328 px, which is a design change.

### 3.4 Copy rules computed on the client (from the package README)

- Band word and glyph: from `score.band` only, never from the number.
- Line under the number: Very likely false (0–14), Likely false (15–29), Leans false (30–44), Evenly balanced (45–55),
  Leans true (56–69), Likely true (70–84), Very likely true (85–100); then "About N in 10 posts scored near X turned out
  true", rounded to the nearest 10, "About half" near 50. The wording for scores near 0 and 100 isn't drawn and is added
  to G5. With `basis = fact_check` the line is "Rated “{rating_text}” by {publisher_name}." instead.
- What moved it from 50: at most three rows (Author's record, Post text, Voters), 4 px per point, scaled down when a value
  is above 10 so the longest bar is 40 px. Values use the minus sign U+2212 and "+" ("−6", "+4", "0").
- Dates: "12 Oct 2026" in the user's time zone, with a fixed month table. `Intl` in `en-GB` writes "Sept", but the design
  writes "Sep".
- Voters text: "{weight %} weight: {share}% {Real|Fake} from about {round(n_eff)} weighted votes.", taking the majority side.

---

## 4. The extension

### 4.1 Manifest V3 (NFR-CP-1)

```json
{
  "manifest_version": 3,
  "name": "CrowdTrust",
  "minimum_chrome_version": "116",
  "action": { "default_title": "Check with CrowdTrust", "default_icon": { "16": "icons/icon-16.png", "32": "icons/icon-32.png" } },
  "icons": { "16": "icons/icon-16.png", "32": "icons/icon-32.png", "48": "icons/icon-48.png", "128": "icons/icon-128.png" },
  "side_panel": { "default_path": "sidepanel.html" },
  "background": { "service_worker": "background.js", "type": "module" },
  "permissions": ["sidePanel", "contextMenus", "storage", "scripting", "identity"],
  "host_permissions": ["https://x.com/*", "https://twitter.com/*", "<API origin from VITE_API_BASE_URL>/*"],
  "content_scripts": [{ "matches": ["https://x.com/*", "https://twitter.com/*"], "js": ["content.js"], "run_at": "document_idle" }],
  "key": "<VITE_EXTENSION_PUBLIC_KEY>"
}
```

The build writes the bracketed values from configuration. Chrome 116 is needed for `chrome.sidePanel.open()` from a user
gesture. Host access is only to X and the API: no `<all_urls>`, no `tabs` permission.

### 4.2 Entry points (FR-CL-1)

- **Toolbar icon.** `chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true })`. When the panel opens, it reads
  the active tab's URL (allowed by the X host permission). On `https://(x|twitter).com/<user>/status/<id>` it starts a
  check of that post; anywhere else it shows 01.
- **Right-click on a post.** `chrome.contextMenus.create({ id: 'check', title: 'Check with CrowdTrust', contexts:
  ['page', 'link', 'selection'], documentUrlPatterns: [x.com, twitter.com] })`. The content script listens to
  `contextmenu` and remembers the nearest `article` and its status link (the `<a>` around its `<time>`). On
  `contextMenus.onClicked`, the service worker calls `chrome.sidePanel.open({ tabId })` straight away (still within the
  user gesture), asks the content script for the post, and passes it to the panel through `chrome.storage.session`. The
  panel shows 03 at once. If no post is found under the pointer, it falls back to `info.linkUrl` if that is a status
  link, then to 01.
- **Paste box** in 01, 04 and 20: the same check flow as the website.
- No sign-in is needed for any of these (FR-CL-1).

### 4.3 Capturing `page_text` (FR-CL-5, D3)

- The content script reads the post's visible text (`[data-testid="tweetText"]` inside the article, falling back to the
  article's `innerText`), the handle and the `<time datetime>`. It normalises whitespace and cuts the text to 5,000 characters.
- The request is `{ url, page_text }`. The server uses `page_text` only if it can't read `url` and scores it as pasted
  text. The handle and date read from the page are used only to draw the header while the check runs (03); the result's
  header always comes from `R.post`.
- X's markup changes often, so the selectors live in one file with a unit test against saved sample markup (no real user
  data). If they fail, the check is sent without `page_text`, and a `422` shows 04.
- Nothing is read until the user asks for a check. The script never reads other posts, never scrolls, never logs in.

### 4.4 Toolbar icon by band

After each result, the service worker calls `chrome.action.setIcon({ tabId, path: { 16:
'icons/toolbar-{band}-16.png', 32: 'icons/toolbar-{band}-32.png' } })` and
`chrome.action.setTitle({ tabId, title: 'CrowdTrust: Trust Index 51, Uncertain' })`, so the band isn't shown by colour
alone. No score (gate stopped, error, 01) restores the default icon. When the tab goes to another URL
(`chrome.tabs.onUpdated` with a `url` change, which the X host permission makes visible), it resets.

### 4.5 Last-seen score for state 13

- `chrome.storage.local` key `seen:{post_id}` → `{ trust_index, seen_at }`, written each time the panel shows a score.
  At most 500 entries; the oldest are dropped. Only post IDs and scores are stored: no text, no user data.
- When a result's `trust_index` differs from the stored one, the panel fetches `GET /posts/{id}/history`, takes the
  newest entry, and shows 13's change line (G10 for causes other than a fact-check). Then the stored score is updated.
- No sign-in is needed. The website has no state 13.

### 4.6 Sign-in inside an MV3 extension (FR-VT-1, FR-VT-7, NFR-SC-1)

- Firebase Auth from `firebase/auth/web-extension`, initialised in the side panel page, with `indexedDBLocalPersistence`.
  The panel is the only extension page that signs in.
- **Email:** `createUserWithEmailAndPassword` (14c), `sendEmailVerification` (14d), `signInWithEmailAndPassword` (G12).
  The password goes only to Firebase; it is never stored or sent to the CrowdTrust API.
- **Google (decided):** `chrome.identity.launchWebAuthFlow({ interactive: true })` opens Google's OAuth page with
  `response_type=id_token`, a nonce and `redirect_uri=https://<extension id>.chromiumapp.org/`, so any Google account can
  sign in. The returned ID token goes to `GoogleAuthProvider.credential(idToken)` → `signInWithCredential`. It needs a
  Web OAuth client with that redirect URI and a stable extension ID (the manifest `key`); both are public values, from
  configuration. A closed window gives 14e2; any other error gives 14e.
- **Order (14 → 14b → 14c → 14d → vote):** the vote the user chose is held in memory and sent only after a verified
  sign-in. "Not now" or Close drops it.
- **Every vote and account call** gets `await user.getIdToken()` (Firebase refreshes it when needed) as
  `Authorization: Bearer`. After verifying, `getIdToken(true)`, so the new token carries `email_verified`. The client
  never decides who may vote; it shows `crowd.can_vote` and reacts to 401/403/409/429.
- On the website: `firebase/auth` with `signInWithPopup` (Google) from the tap itself, so phone Safari allows the popup;
  email as in the extension.

---

## 5. Mock API and tests

### 5.1 Mock API

- **`shared/mock/server.mjs`**: a small Node `http` server with no dependencies, on `http://localhost:4010`, serving only
  the paths in `openapi.yaml`. It validates each request body and its `Authorization` header against the spec (with
  `ajv`) and answers `400` like the real API would if the client gets the contract wrong.
- **Fixtures** (`shared/mock/fixtures/*.json`): one per state, built from the package's sample data (Samples A to D,
  pasted text, the city-buses timeline), so a rendered state can be compared one-to-one with its screen file. Error
  states use the spec's `Error` schema. `CheckDone` and `CheckRunning` from the spec are fixtures too.
- **Contract test**: every fixture is validated against its response schema, so a fixture can't contain a field the API
  doesn't define.
- **Scenarios**: in tests, Playwright routes API requests to the fixtures with `page.route`; no server is needed. For
  hand testing, `npm run mock` starts the server and `GET /__mock/scenario?name=08` picks the fixture set (this route
  exists only in the mock).
- **Fake auth** (`VITE_AUTH_MODE=fake`): signs in a sample user and issues `mock-token-…` tokens that the mock accepts,
  so voting can be tested without Firebase or real accounts.
- **Prism** (`npx @stoplight/prism-cli mock docs/api/openapi.yaml`) can still be run without installing it, to see the
  spec's own examples. It isn't the main mock, because the spec has only two examples and the screens need about thirty states.

### 5.2 Unit tests (Vitest, in `npm run test`)

- API client: 200, the 202 → poll → done path (and failed), every error code to its state, the token header present on
  vote and account calls and absent on public ones, aborting on Cancel, HTTPS-only base URL in production mode.
- State selection: every fixture → the expected state ID.
- Copy rules (3.4): band lines at every boundary (14/15, 29/30, 44/45, 55/56, 69/70, 84/85), signed values, bar widths
  and scaling, dates including "Sep", the voters sentence.
- **Markup parity**: each state is rendered in jsdom from its fixture and compared with the `<body>` of its package
  screen file, after normalising whitespace, `href="#"`, inline SVG paths and the listed intended differences (3.2 and
  3.3). This test is what holds "same markup, same words".
- Content script selectors against saved sample markup; `chrome.storage` last-seen logic with a fake `chrome`.

### 5.3 Browser tests (Playwright, `npm run test:e2e`)

- **Screenshots next to the package screens.** A setup project screenshots each package file and each app state under the
  same conditions: Fira Sans loaded, `prefers-reduced-motion: reduce` (so the marker sits on the score, as the README
  says), a frozen clock for the progress states (03 at 1 s, 06 at 4 s). The app's screenshot is compared with the package
  screenshot by `toHaveScreenshot` with a small tolerance (for example `maxDiffPixelRatio: 0.002`, for anti-aliasing).
  - Panel: 360 px, 700 px tall for sheet states; also a no-overflow check at 320 px.
  - Website: 1280, 390 and 360 px (360 has no reference drawing; it's checked for sideways scroll and cut-off text).
  - A side-by-side HTML report (reference | build | diff) is uploaded as a CI artifact and its images go in the PR.
- **Motion**: with motion on, the marker's sampled positions match the README (50 → 52.8 at 240 ms → 51 at 600 ms in 16);
  with reduced motion, it is placed at once and the bar steps once a second. The hint at 3 s and Cancel at 20 s.
- **axe** (`@axe-core/playwright`, tags `wcag2a wcag2aa wcag21a wcag21aa wcag22aa`, plus `best-practice` reported) on
  every state and page: 0 violations required. Results are saved as JSON and summarised in each PR.
- **Keyboard**: for each state, the Tab order of the app equals the Tab order of the package screen. Sheets: focus moves
  in, stays in, Escape closes, focus returns to the control that opened it.
- **Extension**: Playwright's Chromium loads `extension/dist` with `launchPersistentContext` and `--load-extension`. The
  side panel page is opened as a tab at 360 px (Playwright can't drive Chrome's side panel frame itself). A fixture page is
  served at `https://x.com/sample_city_news/status/…` through `context.route`, so the content script runs on it. Tests:
  the context menu item exists; a check sends `{ url, page_text }`; `setIcon` gets the band's paths; state 13 after the
  stored score changes.
- **CI**: the current CI runs `npm run test`, not `test:e2e`. **Decided:** PR 3 adds one step to the `node` job of
  `.github/workflows/ci.yml`: `npx playwright install --with-deps chromium`, then `npm run test:e2e --if-present` in
  each package. That keeps `npm run test` fast and without a browser.

---

## 6. Pull requests, in order

Branch names follow the README (`<type>/<F-number>-<short-name>`). Each PR targets `main`, uses the PR template, and is
opened for review, never merged by me. Each UI PR includes its screenshots next to the reference screens, its axe
results and passing CI.

| # | Branch | Contents | Done when |
|---|---|---|---|
| 1 | `docs/F1-ui-package` | `shared/ui/` (the package as it is, whitespace fixes from pre-commit only); decision record 0003; `shared/README.md`; this plan | Hygiene and gitleaks pass; the package is unchanged |
| 2 | `docs/api-front-end-gaps` | API v1.1 in `openapi.yaml`: G1, G2, G3, G4 and G9 together, contract first (NFR-MT-1); the backend lead agrees before merge | Spec validates |
| 3 | `chore/F1-front-end-tooling` | `package.json` with `lint`, `test`, `test:e2e`, `build` in `extension/` and `web/`; TypeScript, ESLint, Vite, Vitest, Playwright configs; aliases to `shared/` and `@ui`; the new names in `.env.example`; the CI step (5.3) | CI green on empty apps |
| 4 | `feat/F1-api-client-mock` | Generated `schema.d.ts`; API client, polling and errors; mock server; fixtures for every state; contract tests | Every fixture validates against the spec |
| 5 | `feat/F1-result-panel` | Shared UI parts and the result panel: 01, 03–13, 07d, 11d, 16d, 18, 20, 20b; the paste-box name fix; the landmark fixes; reference screenshots | Markup parity, screenshots and axe pass for those states |
| 6 | `feat/F1-extension-shell` | Manifest, side panel, toolbar and context-menu entry points, content script and `page_text`, `setIcon`, last-seen storage (13), wired to the mock | Extension tests pass in Playwright |
| 7 | `feat/F1-sign-in-and-voting` | `AuthPort`, the Firebase extension adapter with `launchWebAuthFlow`, fake auth, sheets as `<dialog>`, 14–17, 14b–14e2, 19, 19b, the votes list | Sheet focus tests; vote calls carry the token; nothing sent before a verified sign-in |
| 8 | `feat/F2-website` | 21, 22, 23 (with the chart fix), web sign-in and account (G8), the Firebase web adapter, 1280/390/360 px tests | No sideways scroll at 360 px; screenshots and axe pass |
| 9 | `feat/F14-needs-votes` | Page 24 (Could), on the G3 endpoint from PR 2 | Screenshots and axe pass |

PR 5 is the largest. If it goes much over 1,000 changed lines (fixtures excluded), it splits into the verdict and
reasons parts, then messages and history.

---

## 7. Decisions (31 Oct 2026)

1. Stack: plain TypeScript with a DOM helper and Vite (1.1, A).
2. Shared folder: a top-level `shared/` with decision record 0003 (2.1, A). The UI package lives in `shared/ui/`, not
   under `docs/`.
3. CI: the Playwright step is added to `ci.yml` in PR 3.
4. API gaps: G1, G2, G3, G4 and G9 change together in `openapi.yaml`, in PR 2, before any client code uses them.
5. Design gaps (G6–G8, G10–G18): answered by the Extension and Backend Lead. Until then, the proposed answers in 3.2 are
   built and listed in each PR.
6. Chart at 360 px: 92% scaling (3.3).
7. Google sign-in in the extension: `launchWebAuthFlow` (4.6).
8. Code comments: minimal, keywords only, at most two sentences, no defensive explanations.
