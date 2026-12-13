# web/ — Web version (F2)

Paste a link or text to get a score, on a desktop or phone browser. Covers posts from WhatsApp, Facebook and TikTok as pasted text or links. Rebuilt from the QTrust website; reuses the extension's side-panel components (`shared/`) and the same API and accounts.

## Pages

| File | Page |
|---|---|
| `index.html` | Home: the paste box, where the check runs (21 to 21c), and an example result that plays its check once |
| `result.html` | A post's result: the home hands over the result of its check; `?post=<id>` reads a stored result |
| `how-it-works.html` | How the score works, its limits, the record on Ethereum and your data |
| `privacy.html` | The privacy policy: what is kept, for how long, how to delete it, authors, the record on Ethereum |
| `needs-votes.html` | Uncertain posts with few votes, for signed-in users (F14) |
| `account.html` | The signed-in user's account, vote weight, votes with how each one settled, and deletion |
| `new-password.html` | Where the password-reset (28 to 28c) and email-verification (29, 29b) links land |

`harness.html` renders one panel state from the fixtures; it is for development and tests only and is not in the production build.

Each page is a header, one `main` and a footer, all children of `body`, so a short page fills its window (UI Pass 7.8); the pages whose main a script renders load with an empty `<main id="app">` in its place.

## The home

- `src/hero.ts`: the box and the check, which runs on the home (21c): Checking this post… and the bar take the place of the box and Check in the same card, which keeps them, invisible and inert, so nothing under it moves. Cancel and a check without a result return to the box as it was, with its text. A message stands under the box (21b), in the panel's words where the website has none of its own; one about what is in the box marks it invalid, one about the service doesn't. A result opens `result.html?post=<id>` and is handed over in `sessionStorage`, so the result page shows it at once. What a check gives waits while a dialog (27 to 27g) is open over the page, so nothing typed there is lost; a full-page sign-in that takes the page meanwhile comes back to the check.
- In a wide window less than 800 px tall, which the screens are not drawn for, the same parts stand closer together, so that at 735 px the whole example is in the window with the box (`shared/src/styles/fixes.css`).
- `src/example.ts`: the Example result, drawn as 21 draws it. `js/ct.js` plays only what is in the page when it loads, and the example comes later from the API, so its `replay()` and `glideInView()` are reproduced here with `CT.progress` and `CT.glide`, with the head script's `ct-replay` class and `data-ct-replay-on` as in `ct.js`. Under a message, a check or a dialog the example is drawn at rest, as 21b, 21c and 27 to 27g draw it.
- Enter in the box is `js/ct.js`'s: it submits the form. 22b's Check this post comes back to the home and checks there.
- No form on the site is sent by the browser (`src/site.ts`): until a page's script is ready, Enter or Check does nothing, and the text never ends up in the address.

`src/home.test.ts` compares the home's markup with 21, 21b and 21c, and the dialogs' with 26b and 27 to 27g, after the documented fixes (`shared/src/test/parity.ts`); `tests/` compares screenshots of every page and dialog with its screen at 1280 and 390 px. `tests/retries.spec.ts` tests the client's own retries, the 30 s a running check is polled, and the vote buttons while a vote is out (`shared/README.md`).

## The result page

- `src/pages/result.ts` puts the panel's result view in place of the page's main (`src/view.ts` lays it out as 22). Its post card ends with Show all, hidden while the text is whole. A link whose result can't be read now (20, 20b, 20d) keeps its address, says why and offers Try again, laid out as 22b, which is a link with no result.
- `src/more.ts`: a long text (22g, 22h). `js/ct.js` binds Show all only for buttons that are in the page when it loads, and the result page draws its card later, so its `fitMore()` and click handling are reproduced here: eight lines show, a text is cut only when that hides more than three lines, the lines are counted again on a resize and when the fonts load, an open text is left as it is, and Show less keeps the button in view.
- `src/dialogs.ts`: How this score was built (22e) and Score history (22f) open as dialogs over the result, with the panel's ledger and history list inside, and not as pages in the column. Close, Escape and a click on the scrim close a dialog, and focus returns to the link that opened it; Score history's How it works goes to How it works at The record on Ethereum. Which words mattered (22i to 22l) is `js/ct.js`'s button inside the first dialog, and the answer to its `ct-words-ask` is `answerWords()` from `shared/src/ui/words.ts`, the same as the panel's.
- Report a problem (22c, 22d) is the panel's sheet, opened by `VoteFlow` as a dialog; 22 has no fact-check, so it offers two choices.
- The scrim closes only those two dialogs, which only show. The website's forms (sign in and sign up, Report a problem, Delete account) stay open on a click outside them, as the panel's sheets do, so nothing typed is lost; and a press that starts inside a dialog, such as a drag that selects text, closes nothing.

`src/result.test.ts` compares the result's markup with 22, 22c to 22h and the sections of 22j to 22l; `tests/result.spec.ts` compares screenshots of 22c to 22l with their screens at 1280 × 800 and 390 × 844, runs axe, checks 360 px for sideways scroll, and tests the dialogs (focus in and kept, the ways to close, focus returned), Show all and Show less, and the four states of the words section. `page.route` plays the service's answers about the words, so no test changes the mock's scenario under another.

## Sign-in with Google

- `src/auth/google.ts` chooses how (4.1.7, C.2): on a phone (by its user agent: iPhone, iPod, or Android that says Mobile) and when the browser blocks the popup (`auth/popup-blocked`), a full-page redirect; otherwise a popup. It is the rule for a sign-in from the header too. `src/auth/firebase.ts` gives it the SDK's calls.
- The redirect loads the page again, so the vote chosen before waits in `sessionStorage` (`src/auth/held.ts`), put there right before the page leaves. Every page takes it at its start, once, and asks what the redirect came back with (`VoteFlow.resumeRedirect`): signed in, the vote is sent if its post is the result on the page, and dropped if not; a newer tap on Fake or Real wins over it; back without a sign-in, the result shows the cancelled line, and after a failure 14e keeps the vote for Try again. A vote that can't be kept is dropped; the redirect itself needs the tab's storage, and without it ends in 14e.
- A page that left, and that Back brings from the browser's cache, is loaded again.

`tests/redirect-sign-in.spec.ts` runs it with the fake sign-in, which leaves the page and comes back (`ct:fake-google` and `ct:fake-redirected` in `sessionStorage`, in tests only). The real redirect runs only on the live site: `docs/setup/deployment.md` says what to try there.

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

## The content security policy

Firebase Hosting sends the site's pages the content security policy in `../firebase.json` (4.1.7, table 4.6; what it allows and why is in `docs/setup/deployment.md`). `npm run build` checks the built pages against it: the home's inline head script must have its sha256 in `script-src` (a change to that script fails the build, which prints the new hash to put there), scripts and stylesheets come from the site, and the HTML has no `<style>`, `on…=` or `style=`. Scripts may set `style` attributes. `npm run test:e2e` also runs the `csp` project: `tests/csp.spec.ts` against the test build (`vite build --mode test` into `dist-test/`), served by `vite preview` on port 4173 with `firebase.json`'s headers, the mock's origin standing for the API's and `localhost` for the sign-in domain. A violation the page reports, or a console message about the policy, fails the test. The dev server injects its styles by script, so the other tests can't run under the policy.
