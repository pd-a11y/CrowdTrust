# Real Firebase sign-in for the extension and the website

The front end signs in with Firebase Authentication (C-7): email and password in both, Google through `chrome.identity.launchWebAuthFlow` in the extension and on the website by popup on a desktop, by a full-page redirect on phones and when the browser blocks the popup (4.1.7, C.2). Tests and the mock use a fake sign-in. This page connects a real Firebase project.

Do these steps once per Firebase project. Every value goes into your local `.env` (copied from `.env.example`), never into the repository or a chat.

## 1. Firebase project and web app

Use the Firebase project the backend runs in.

1. Firebase console → Project settings → General → Your apps → Add app → Web. No hosting needed.
2. Copy four values from the config it shows into `.env`:

   ```text
   VITE_FIREBASE_API_KEY=
   VITE_FIREBASE_AUTH_DOMAIN=
   VITE_FIREBASE_PROJECT_ID=
   VITE_FIREBASE_APP_ID=
   ```

   The web API key identifies the project and is visible to anyone who loads the page. It still stays out of Git, because the hygiene check rejects Google API keys.

3. Google Cloud console → APIs & Services → Credentials → the "Browser key" Firebase made: under API restrictions, allow only Identity Toolkit API and Token Service API.

## 2. Sign-in methods

Firebase console → Authentication → Sign-in method:

- Enable **Email/Password**. Leave "Email link" off.
- Enable **Google**. Set the project's public name to CrowdTrust and a support email.
- Google on the hosted website: Google Cloud console → APIs & Services → Credentials → the OAuth client "Web client (auto created by Google Service)", not the extension's of step 4 → Authorized redirect URIs: add `https://<project id>.web.app/__/auth/handler`, and leave those that are there. In production the sign-in domain, `VITE_FIREBASE_AUTH_DOMAIN` in `config/prod.env`, is the website's own Hosting domain, not the `firebaseapp.com` one the console shows (4.1.7, C.2): the sign-in's frame is on that domain, and a browser that blocks third-party storage gives the frame none when the website is another site. Without the address Google refuses the sign-in with `redirect_uri_mismatch`.

Authentication → Templates:

- Email address verification: the link the user opens in 14d. The default template works.
- Password reset (14g and 14h): edit the template → **Customize action URL** → `https://<website>/new-password.html` (in development `http://localhost:5173/new-password.html`). The link then opens 28, Choose a new password, on the website; an old or used link opens 28c. The action URL applies to every template, so the verification link opens the same page, which handles it too.

## 3. A fixed extension ID

Chrome gives an unpacked extension a new ID on each machine unless the manifest has a `key`. Google sign-in and Firebase both need the ID.

```bash
cd extension
npm run key -- ../../crowdtrust-extension-key.pem
```

- The private key goes to the path given, which must be outside the repository. Keep it; the Chrome Web Store upload needs the same key to keep the ID.
- Copy the printed `VITE_EXTENSION_PUBLIC_KEY=…` line into `.env`. It is the public half.
- Note the printed extension ID, redirect URI and authorized domain for the next two steps.

Each team member who loads the extension uses the same public key, so everyone gets the same ID.

## 4. Google sign-in in the extension

Google Cloud console (same project) → APIs & Services:

1. OAuth consent screen: user type External, app name CrowdTrust, scopes `openid`, `email`, `profile`. While the app is in Testing, add each tester's Google account under Test users.
2. Credentials → Create credentials → OAuth client ID → **Web application** (not "Chrome extension": `launchWebAuthFlow` needs a Web client).
3. Authorized redirect URIs: `https://<extension id>.chromiumapp.org/`.
4. Copy the client ID into `.env` as `VITE_GOOGLE_OAUTH_CLIENT_ID`. The client secret is not used; don't copy it anywhere.
5. Only if this OAuth client is in a different Google Cloud project than Firebase: Firebase console → Authentication → Sign-in method → Google → Web SDK configuration → Whitelist client IDs from external projects, add the client ID.

## 5. Authorized domains

Firebase console → Authentication → Settings → Authorized domains:

- `localhost` (there by default) for the website in development
- `chrome-extension://<extension id>` for the extension
- the website's domain, once it is hosted

## 6. Try it against the mock API

Real sign-in works before the backend exists: the mock accepts any Bearer token.

```text
VITE_AUTH_MODE=firebase
```

Add this line to `.env`, then:

```bash
cd web
npm run mock
```

In a second terminal:

```bash
cd web
npx vite
```

Open http://localhost:5173, check a post and vote: sign in with Google or create an email account, then verify it from the email. The redirect does not come back signed in here: the site's host is not the sign-in domain (`docs/setup/deployment.md` says where it can be tried).

For the extension:

```bash
cd extension
npm run build:dev
```

Load `extension/dist` at `chrome://extensions` (Developer mode, Load unpacked). The ID shown there must match the one from step 3.

`npm run test` and `npm run test:e2e` always use the fake sign-in and the mock, whatever `.env` says.

## Checklist

| Step | Check |
|---|---|
| 14 → 14b → 14c | Create an account with email; the verification email arrives |
| 14d | "I've verified it" after opening the link sends the vote |
| 14 → Google | The Google window opens, any account can sign in, the vote is sent |
| 14e2 | Closing the Google window shows "Sign-in cancelled" |
| Google on a phone, on the live site only | The page goes to Google and comes back signed in, and the vote chosen before is sent once; Back from Google's page shows "Sign-in cancelled" |
| 19 | Account shows the email and "Signed in with Google" or "with email" |
| Firebase console | The new users appear under Authentication → Users |

Deleting an account (19b) needs the backend: `DELETE /me` deletes the Firebase user on the server.
