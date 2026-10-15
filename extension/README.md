# extension/ — Chrome extension (F1)

Owner: Extension and Backend Lead. Milestone 012 (16 Nov – 20 Dec 2026).

Checks an X post with one click on the toolbar icon or a right-click on the post, and shows the Trust Index, its main reasons and the score history.

Design notes:

- The interface lives in the Chrome side panel (`chrome.sidePanel`, Chrome 114+), not a popup, so it stays open when the user clicks the page.
- Sign-in uses Firebase Auth imported from `firebase/auth/web-extension`. Email and password, email link and `signInWithCredential` work directly. Google sign-in gets a token with `chrome.identity` and passes it to `signInWithCredential`.
- The extension talks only to the CrowdTrust API. It never holds an admin key, a password or a database URL.
- The last score seen for each post is kept in `chrome.storage`, so a changed score can be flagged without sign-in.
