// Firebase Auth in the MV3 extension; Google through launchWebAuthFlow (plan 4.6).
import { initializeApp } from 'firebase/app';
import * as fb from 'firebase/auth/web-extension';
import { config } from '@shared/config';
import { firebaseAuthPort } from '@shared/auth/firebase';
import { AuthError, type AuthPort } from '@shared/auth/port';

async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

/** Google's OAuth page in a Chrome window; any Google account. */
async function googleIdToken(): Promise<{ idToken: string; rawNonce: string }> {
  const rawNonce = crypto.randomUUID();
  const url = new URL('https://accounts.google.com/o/oauth2/v2/auth');
  url.search = new URLSearchParams({
    client_id: import.meta.env.VITE_GOOGLE_OAUTH_CLIENT_ID as string,
    response_type: 'id_token',
    redirect_uri: chrome.identity.getRedirectURL(),
    scope: 'openid email profile',
    nonce: await sha256(rawNonce),
    prompt: 'select_account',
  }).toString();
  let redirect: string | undefined;
  try {
    redirect = await chrome.identity.launchWebAuthFlow({ url: url.href, interactive: true });
  } catch (e) {
    throw new AuthError(/did not approve|cancel|closed/i.test(String((e as Error)?.message)) ? 'cancelled' : 'failed');
  }
  const idToken = redirect && new URLSearchParams(new URL(redirect).hash.slice(1)).get('id_token');
  if (!idToken) throw new AuthError('failed');
  return { idToken, rawNonce };
}

export function extensionAuth(): AuthPort {
  const app = initializeApp(config.firebase);
  const auth = fb.initializeAuth(app, { persistence: fb.indexedDBLocalPersistence });
  return firebaseAuthPort(fb, auth, async () => {
    const { idToken, rawNonce } = await googleIdToken();
    const credential = new fb.OAuthProvider('google.com').credential({ idToken, rawNonce });
    return (await fb.signInWithCredential(auth, credential)).user;
  });
}
