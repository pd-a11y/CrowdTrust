# extension/ — Chrome extension (F1)

Checks an X post with one click on the toolbar icon or a right-click on the post, and shows the Trust Index, its main reasons and the score history.

- The interface lives in the Chrome side panel (`chrome.sidePanel`, Chrome 116+), not a popup, so it stays open when the user clicks the page.
- The result panel, the API client and the sign-in flow are shared with the website (`shared/`).
- The content script reads a post's visible text, handle and date only when the user asks for a check, and only on `x.com` and `twitter.com`. The server reads the post itself; the page text is a fallback, scored as pasted text.
- Sign-in uses Firebase Auth imported from `firebase/auth/web-extension`. Email and password work directly. Google sign-in gets an ID token with `chrome.identity.launchWebAuthFlow` and passes it to `signInWithCredential`.
- The extension talks only to the CrowdTrust API. It never holds an admin key, a password or a database URL. Host access is X and the API origin only.
- The toolbar icon shows the current post's band, with the score in its title, so the band is never colour alone.
- The last score seen for each post is kept in `chrome.storage.local` (post IDs and scores only), so a changed score can be flagged without sign-in. The reader's own answers to Was this explanation helpful? are kept there too, so a thumb stays pressed; the API counts the answers and keeps the reports, with no account (NFR-PR-1). Clear data on this device, on the account page, forgets all of these and keeps the sign-in and the privacy consent.

## Run it

Node.js 22. From this folder:

```bash
npm ci
npm run build:dev   # development build into dist/, against the mock API and fake sign-in
```

Load `dist/` at `chrome://extensions` (Developer mode, Load unpacked). Start the mock from `web/` with `npm run mock`. Real sign-in needs a fixed extension ID and a Google OAuth client: `docs/setup/firebase.md`.

```bash
npm run lint        # tsc, eslint
npm run test        # vitest: manifest, content-script selectors, icon, last-seen storage, Clear data
npm run test:e2e    # playwright loads dist/ into Chromium: entry points, page text, voting, the Menu (where Playwright’s Chromium can’t start: CT_BROWSER_CHANNEL=chrome CT_HEADED=1 runs them in the installed Chrome, in a window)
npm run build       # production build; fails if the output still holds mock or fake sign-in code
npm run key -- <path outside the repository>.pem   # generates the manifest key that fixes the extension ID
```
