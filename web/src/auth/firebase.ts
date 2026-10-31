// Firebase Auth on the website; Google through a popup opened by the tap itself (phone Safari).
import { initializeApp } from 'firebase/app';
import * as fb from 'firebase/auth';
import { config } from '@shared/config';
import { firebaseAuthPort } from '@shared/auth/firebase';
import type { AuthPort } from '@shared/auth/port';

export function webAuth(): AuthPort {
  const auth = fb.getAuth(initializeApp(config.firebase));
  return firebaseAuthPort(fb, auth, async () => (await fb.signInWithPopup(auth, new fb.GoogleAuthProvider())).user);
}
