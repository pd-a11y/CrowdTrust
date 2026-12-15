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
| `api/` | The API client, its retries, polling a running check, errors, the generated types, and in `types.ts` their names as the client uses them (`blended_band`, `check_failed`, the `correction` cause, the word details' answer, which `explanation()` asks for, and the private record, contract v1.12) |
| `auth/` | `AuthPort`, the vote flow (sheets, consent, pending vote, the Menu, Report a problem, the return from a full-page sign-in with Google, which the website's phones use), the Firebase adapter's shared half and the fake sign-in used by tests and the mock |
| `feedback.ts` | Where Was this explanation helpful? (FR-CL-7) and Report a problem (FR-CL-8) go: a port; `apiFeedback` sends them to the API and keeps the reader's own answer on the device, so the thumb stays pressed; `localFeedback` is device-only, for a host without the API |
| `model/` | Input parsing, the copy rules computed on the client (band lines, the calibration note, signed values, dates) and what this version knows of the API's values: a result it can't draw gives 20e, an unknown detail is left out; in `words.ts`, the words of an answer it can show, their groups and bars |
| `ui/` | `h()` (creates nodes and sets `textContent`, never `innerHTML` with data), icons, parts, sheets, and `words.ts`: Which words mattered (an optional feature beyond the requirements, system design 4.1.5), the button, its section and the template with the asking state on every details page, the section's states (16e to 16h) and `answerWords`, the client's side of the ask, which the website's 22e dialog can reuse |
| `panel/` | The result panel's controller and views, used by the side panel and the website |
| `styles/fixes.css` | Additions to the UI package: sheets as native `<dialog>`, the home in a wide window less than 800 px tall, and the interaction details beyond it (the sheet's slide-in, hover and press transitions). None of them changes a screen at rest in a window it is drawn for |
| `test/` | Markup parity with the screen files, and the states each fixture renders |

Every request names its client in `X-Client-Version` (system design 4.1.3): `extension-` and the manifest's version, or `web-` and the first seven characters of the commit the website was built from (`dev` for a build made outside GitHub Actions, `test` in tests). A host that gives `createApi` a source of recognition failures (the extension) also reports, in `X-Client-Recognition-Failures`, how many times it failed to recognise a post since the last report the server answered (table 4.10, appendix B.13): at most 99 a request, never twice for the same failures. Both are plain values, with no address and no text.

The client sends a request again by itself when the service is busy or can't be reached (system design 4.1.3, appendix B.4): a check and its polls, a vote, the agreement to the privacy notice, and the reads of a post, of Your votes, of Needs votes and, for its page, of the account, all idempotent. An answered 429 or 503 is sent again after its `retry_after` (from the Error object, else the `Retry-After` header), as long as these waits come to at most 7 s; the hosting platform's 429 or 503, which has no Error object, and a request that got no answer, after about 1, 2 and 4 s, each times a random factor from 0.5 to 1.5. At most three retries, none while the browser says it is offline, and none after Cancel, a new check or another post. Then, or for a longer `retry_after`, the reader sees the error as before and tries again. Everything else is sent once: Which words mattered (the reader's own Try again), the history and, at a vote, the account (a result and a vote go on without them), Delete account, and the feedback. `retry` in `client.ts` is off by default, so a new route is sent once unless it says otherwise.

A running check is polled once a second for at most 30 s from the first answer that says it runs (4.1.3, 4.2.2); then the reader sees busy (20) with the text kept, and Try again asks again. While a check runs, the same post submitted again sends nothing: an X link is the same post by its status number, however it is written; Check anyway is a check of its own. From the tap on Fake or Real until the vote's answer is drawn, the two buttons don't respond (B.5). A check's answer, a counted vote's and a result read again, which would draw the page anew, wait until no sheet is open, so that none is taken away with what is typed in it (`VoteFlow.whenClear` for a check's); Your votes, How this score was built and Score history that come while one is open are dropped. A sheet that closes gives the focus to the control that opened it, or to the one drawn in its place.

A correction (system design 4.2.5) has no frame in the UI package yet, so its words are this package's own, built as the frames beside them are. A history entry whose cause is `correction` reads “Fact-check removed” in Score history (18) and “fact-check removed” in the change line (13): “Changed from 10 on 14 Oct 2026: fact-check removed.” On the day of the correction the post takes no votes (`cannot_vote_reason` is `voting_paused`, API v1.7), and where the vote buttons were the status line reads “Fact-check removed. Voting reopens on 15 Oct 2026.”, the day taken from `voting_reopens_on`; a reader who voted keeps “You voted Real.” above it. A reason not to vote that this version doesn't know leaves the vote buttons out, as any detail it doesn't know is left out. The mock's `after_correction` plays the state.

A voter's private record (system design 4.1.6.8; contract v1.12) has two parts, for that voter only. **Your vote weight**, on Account (19, 26), takes its sentence from `record` in `GET /me`: how weight starts and grows while none of the account's votes has been settled, then how many matched a published fact-check and how many didn't. The page is there at once, with the block's title and its link; `GET /me` is asked each time the page opens, and the sentence goes into the block in place, so the focus and an open sheet stay. Without an answer, or from a service that doesn't give `record`, there is no sentence and nothing is guessed. The weight itself has no number anywhere. **Your votes** (19c, 26) ends each row with the line of its `settlement`; a value this version doesn't know, or none, has no line.

The website's reason (system design 4.1.6.2, appendix B.1; contract v1.13) has no frame in the UI package yet, so it is built as the lines beside it are. A result with a `website` item, there exactly when `machine.website_rating` is not null, has a Website line between Author’s record and Post text in What moved it from 50, with its bar on the scale of the largest effect and its points, and a Website row in the same place on How this score was built, whose sentence is the item's label. A result without one has neither. The design's samples have no website rating, so the mock has none either. How it works (23) does not name the website, as the design's How it works page (figure A-7) does not. Its text is the UI package's, apart from two sentences of figure A-7 that the export does not have yet: `web/tests/pages.spec.ts` writes them into that frame before `web/how-it-works.html` is compared with it, as it writes figure A-10's into Privacy (30). A sentence about the website would come with a new export, or with such a fix.

The markup the panel renders is compared one-to-one with the screen files in `ui/screens/`. The differences the app makes on purpose are listed in `src/test/parity.ts`: landmark fixes, sheets as `<dialog>`, and demo-only attributes removed. A `<template>` is compared by its content, which is what `js/ct.js` clones.

Which words mattered is split as the package says (`ui/README.md`, Using it in the extension): `js/ct.js` opens and closes the section, sets the button's label and puts the asking state in from the template, then sends `ct-words-ask`; the controller asks `GET /posts/{post_id}/explanation` and fills that section in place, only while it is open and for the latest ask, and keeps nothing. The answer's line comes in empty and is filled a frame later, as `js/ct.js` does with the working line, so that screen readers announce it. After a 503 or 429, an ask before its `retry_after` has passed waits out the rest. A request that never reaches the service gets the busy line, which the design has no line of its own for yet.

## `mock/`

`node shared/mock/server.ts` (or `npm run mock` in `web/`) serves the paths in `openapi.yaml` on `http://localhost:4010` from `fixtures.ts`, the package's sample data with one timeline per post. The fixtures follow the contract (v1.14) and validate against it (`web/src/contract/`). A feedback or report body the spec doesn't allow gets 400.

`GET /posts/{post_id}/explanation` (B.6) answers with the words of the text that was scored, its score's `model_version` and the text's SHA-256. Sample B's wording, and so the pasted sample, gives 16f's words (22j on the website); Samples A, C (after Check anyway) and D have words made up the same way (`fixtures.words`); any other text is `unavailable`. A post with no result, or none with a score, is a 404. The first ask for a post since the scenario was picked takes `MOCK_DELAY_MS`, as a check does, so 16e and 22i can be seen; later asks read what was saved.

`GET /__mock/scenario?name=<scenario>` picks what the mock plays, and a name it doesn't know plays `normal`. `GET /__mock/requests` counts the API's requests by method and path (`{"POST /checks": 1}`; preflights aren't counted), and `DELETE /__mock/requests` starts the count again. These routes exist only in the mock. Every 429 and 503 with a `retry_after` carries it in the `Retry-After` header too, as the service's do.

| Scenario | What it plays |
|---|---|
| `normal` | The samples as drawn: Sample B's link gives its 13 Oct result (12), Sample A's 07, Sample C's 05, Sample D's 10; a pasted text is scored as Sample B's wording is (11) |
| `busy`, `rate_limited` | Every check gets 503 (20) or 429 (20b) |
| `check_failed`, `unknown_answer` | Every check of a post that can be read gets 422 `check_failed` (20c), or a check status this version doesn't know (20e) |
| `no_connection` | Every check's connection closes with no answer (20d) |
| `slow` | Checks keep running, with their progress, so the bar passes 20 s (06b); picking another scenario lets them finish |
| `after_fact_check`, `not_searched`, `author_removed` | Sample B on 14 Oct (13, 18), after the search for fact-checks timed out (12b), and with its author's record removed (09e, 09f) |
| `after_correction` | Sample B later on 14 Oct, after that fact-check was taken off the post again (system design 4.2.5): the score is 51 once more, the history's newest entry has the cause `correction`, and voting is paused until 15 Oct for every reader (`voting_paused` with `voting_reopens_on`, API v1.7); a vote is 409 `voting_closed`, as on a post whose verdict is published |
| `high_weight`, `rechecks_ended` | Sample D on 14 Oct (10c) and on 13 Nov (12c) |
| `words_unavailable` | Which words mattered answers every post `unavailable`, with no words (16g, 22k) |
| `words_busy`, `words_rate_limited` | Which words mattered gets 503 with `retry_after` 2 (16h, 22l) or 429 with `retry_after` 60 (the rate-limited line); checks and results are as in `normal` |
| `new_account`, `votes_settled` | The reader's account and its votes on two other days. On 13 Oct, just after signing up and before the first vote (19e, 19c3, 26c), so that a vote says new accounts carry less weight (16); and on 20 Nov (19f, 19c2, 26d), with Samples B and D as they are then (13, 12c). In the other scenarios they are the reader's on 14 Oct (19, 19c, 26) |
| `no_consent` | The account is new, has no votes and has not agreed to the privacy notice: `GET /me` answers `privacy_notice_version: null` and a vote is 403 `consent_required` (14b before a vote) until `POST /me/consent` arrives |
| `platform_busy`, `platform_full` | The hosting platform's 429 when no instance is free, with no body and no CORS headers (system design B.4), so the extension reads it and the website sees no answer: for the first two requests after the scenario is picked, the rest as in `normal`; or for every request |
| `busy_once` | The first request after the scenario is picked gets 503 with `retry_after` 1, the rest is as in `normal`: the client's retry brings the result |
| `vote_slow` | A vote is answered after 2 s; the rest is as in `normal` |

In every scenario `urls.unreadable` is a deleted post (04), `urls.unavailable` a post X didn't answer for (04b) and `urls.private` a private post (04c), whose page text is discarded; a short link (`urls.shortLink`) or a link to another site isn't opened (04d). X answers the mock for no other post: when the extension sends the page text, that text is checked as pasted text and the answer is kept under the text's id, never the link's (system design 4.1.3, table 4.9); without it, the post is deleted, or for `urls.unavailable`, X didn't respond. `GET /posts/{id}` answers every post the mock has checked, pasted text included, so a result page can load it again; a checked post outside the samples has a history of one entry, first checked.

With `VITE_AUTH_MODE=fake` (the default outside production) the apps sign in a sample user and send `mock-token-…` tokens, which the mock accepts.
