// Firebase Auth on the website. Google by a full-page redirect on a phone and when the browser blocks the popup, which the
// tap itself opens everywhere else (system design 4.1.7, C.2). The redirect's answer comes through the frame on the sign-in
// domain, so it works only on the website's own Hosting domain (docs/setup/firebase.md).
import { initializeApp } from 'firebase/app';
import * as fb from 'firebase/auth';
import { config } from '@shared/config';
import { firebaseAuthPort } from '@shared/auth/firebase';
import type { AuthPort } from '@shared/auth/port';
import { googleSignIn, isPhone } from './google';

export function webAuth(): AuthPort {
  const auth = fb.getAuth(initializeApp(config.firebase));
  const google = googleSignIn(
    {
      popup: () => fb.signInWithPopup(auth, new fb.GoogleAuthProvider()),
      redirect: () => fb.signInWithRedirect(auth, new fb.GoogleAuthProvider()),
    },
    isPhone(navigator.userAgent),
  );
  return firebaseAuthPort(fb, auth, google, () => fb.getRedirectResult(auth));
}
