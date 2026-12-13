# extension/ — Chrome extension (F1)

Checks an X post with one click on the toolbar icon or a right-click on the post, and shows the Trust Index, its main reasons and the score history.

- The interface lives in the Chrome side panel (`chrome.sidePanel`, Chrome 116+), not a popup, so it stays open when the user clicks the page.
- The result panel, the API client and the sign-in flow are shared with the website (`shared/`), and so is the UI package's `js/ct.js`: in the paste box Enter checks and Shift+Enter starts a new line.
- The content script reads a post's visible text, handle and date only when the user asks for a check, and only on `x.com` and `twitter.com`. The server reads the post itself; the page text is a fallback, used only when X doesn't answer and scored as pasted text, and discarded for a private or deleted post (04c, 04).
- Sign-in uses Firebase Auth imported from `firebase/auth/web-extension`. Email and password work directly. Google sign-in gets an ID token with `chrome.identity.launchWebAuthFlow` and passes it to `signInWithCredential`.
- The extension talks only to the CrowdTrust API. It never holds an admin key, a password or a database URL. Host access is X and the API origin only. Which words mattered, on How this score was built, asks the API for the post's word details (`GET /posts/{post_id}/explanation`, no sign-in) only when the reader opens it.
- Links to the website (How it works, How your vote is weighted, and the privacy policy, `privacy.html`) and to Sepolia Etherscan open in a new tab, through `chrome.tabs.create`.
- The toolbar icon shows the current post's band, with the score in its title, so the band is never colour alone.
- The last score seen for each post is kept in `chrome.storage.local` (post IDs and scores only), so a changed score can be flagged without sign-in. The reader's own answers to Was this explanation helpful? are kept there too, so a thumb stays pressed; the API counts the answers and keeps the reports, with no account (NFR-PR-1). Clear data on this device, on the account page, forgets all of these and keeps the sign-in and the privacy consent. Word details are asked for each time their section opens and are never kept.
- A Check with CrowdTrust that finds no post where the user pointed opens the panel at the paste box (appendix B.13) and adds one to a count in `chrome.storage.local`, a number with no address and no text. The panel's next request reports it in `X-Client-Recognition-Failures` and, once the server has answered, takes it away (table 4.10); every request also names the extension's version in `X-Client-Version`. The count is not the reader's data, so Clear data on this device leaves it.

## Run it

Node.js 22. From this folder:

```bash
npm ci
npm run build:dev   # development build into dist/, against the mock API and fake sign-in
```

Load `dist/` at `chrome://extensions` (Developer mode, Load unpacked). Start the mock from `web/` with `npm run mock`. Real sign-in needs a fixed extension ID and a Google OAuth client: `docs/setup/firebase.md`.

```bash
npm run lint        # tsc, eslint
npm run test        # vitest: manifest (permissions, host access), content-script selectors, icon, last-seen storage, the count of recognition failures, Clear data
npm run test:e2e    # playwright loads dist/ into Chromium: entry points, page text, voting, the Menu, UI Pass 7.9.1's states and links (tests/pass-7-9-1.spec.ts), a voter's private record (tests/private-record.spec.ts), the two timing tests of 4.3.2 and the client's retries (tests/retries.spec.ts)
npm run build       # production build; fails if the output still holds mock or fake sign-in code
npm run key -- <path outside the repository>.pem   # generates the manifest key that fixes the extension ID
```

The browser tests start the mock on port 4010, or use one already running there. `web/`'s browser tests use the same port, so run the two one after the other. Where Playwright's Chromium can't start, `CT_BROWSER_CHANNEL=chrome CT_HEADED=1` (or `msedge`) runs them in the installed browser, in a window. The website's pages that the panel opens in a new tab are stood in for, so `web/` doesn't have to be served.
