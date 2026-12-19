// AuthPort over the Firebase Auth SDK. Each app passes its own entry point (web or web-extension).
import { AuthError, settle, type AuthErrorCode, type AuthPort, type AuthUser } from './port';

interface FbUser {
  uid: string;
  email: string | null;
  emailVerified: boolean;
  providerData: { providerId: string }[];
  getIdToken(force?: boolean): Promise<string>;
}

interface FbAuth {
  currentUser: FbUser | null;
  /** Settles once the stored session has been read; `currentUser` is null until then. */
  authStateReady(): Promise<void>;
}

/** The Firebase Auth functions used; method syntax keeps the SDK's own types assignable. */
export interface FirebaseAuthModule {
  /**
   * Called with every new state of the signed-in user: a sign-in, even as the same account, a sign-out, a reload and
   * new tokens. onAuthStateChanged, by contrast, is called only when the account changes.
   */
  onIdTokenChanged(auth: FbAuth, next: (user: FbUser | null) => void): () => void;
  createUserWithEmailAndPassword(auth: FbAuth, email: string, password: string): Promise<{ user: FbUser }>;
  signInWithEmailAndPassword(auth: FbAuth, email: string, password: string): Promise<{ user: FbUser }>;
  sendEmailVerification(user: FbUser): Promise<void>;
  reload(user: FbUser): Promise<void>;
  signOut(auth: FbAuth): Promise<void>;
  sendPasswordResetEmail(auth: FbAuth, email: string): Promise<void>;
  verifyPasswordResetCode(auth: FbAuth, code: string): Promise<string>;
  confirmPasswordReset(auth: FbAuth, code: string, password: string): Promise<void>;
  /** What an action code is for; for email verification, `data.email` is the address the link was sent to. */
  checkActionCode(auth: FbAuth, code: string): Promise<{ data: { email?: string | null } }>;
  applyActionCode(auth: FbAuth, code: string): Promise<void>;
}

const CODES: Record<string, AuthErrorCode> = {
  'auth/popup-closed-by-user': 'cancelled',
  'auth/cancelled-popup-request': 'cancelled',
  'auth/user-cancelled': 'cancelled',
  'auth/redirect-cancelled-by-user': 'cancelled',
  'auth/email-already-in-use': 'email_in_use',
  'auth/weak-password': 'weak_password',
  'auth/invalid-email': 'invalid_email',
  'auth/invalid-credential': 'wrong_password',
  'auth/wrong-password': 'wrong_password',
  'auth/user-not-found': 'wrong_password',
  'auth/expired-action-code': 'link_expired',
  'auth/invalid-action-code': 'link_expired',
};

export function authError(e: unknown): AuthError {
  if (e instanceof AuthError) return e;
  const code = (e as { code?: unknown } | null)?.code;
  const known = typeof code === 'string' ? CODES[code] : undefined;
  if (known) return new AuthError(known);
  // The reader sees `failed` (Google couldn't be reached); the console names what Firebase said, by its code alone,
  // so that a sign-in method not enabled in the project (auth/operation-not-allowed) isn't taken for a network failure.
  if (typeof code === 'string' && code) console.warn(code);
  return new AuthError('failed');
}

const toUser = (u: FbUser): AuthUser => ({
  uid: u.uid,
  email: u.email ?? '',
  emailVerified: u.emailVerified,
  provider: u.providerData.some((p) => p.providerId === 'google.com') ? 'google' : 'password',
});

/**
 * `google` signs in, and calls `beforeLeave` right before a page leaves for it; `redirected` is the SDK's
 * getRedirectResult, for an app whose page can leave.
 */
export function firebaseAuthPort(
  fb: FirebaseAuthModule,
  auth: FbAuth,
  google: (beforeLeave: () => void) => Promise<FbUser>,
  redirected?: () => Promise<{ user: FbUser } | null>,
): AuthPort {
  const guard = async <T>(run: () => Promise<T>) => {
    try {
      return await run();
    } catch (e) {
      throw authError(e);
    }
  };
  // Asked once: a start that fails (authStateReady rejects) or never ends leaves the reader signed out.
  let known: Promise<void> | null = null;
  const ready = () => (known ??= settle(Promise.resolve().then(() => auth.authStateReady())));
  return {
    ready,
    current: () => (auth.currentUser ? toUser(auth.currentUser) : null),
    // The email's verification (14d) leaves the account the same, so Firebase's onAuthStateChanged never tells of it,
    // and a header drawn for an unverified reader stayed so until the page was loaded again. Every new state comes
    // here, and the listener is told only when the reader, or what is known of them, has changed: an hourly token
    // alone tells nothing.
    onChange: (listener) => {
      let told: string | undefined;
      return fb.onIdTokenChanged(auth, (u) => {
        const user = u ? toUser(u) : null;
        const now = JSON.stringify(user);
        if (now === told) return;
        told = now;
        listener(user);
      });
    },
    token: async (force) => (auth.currentUser ? auth.currentUser.getIdToken(force) : null),
    signInWithGoogle: (beforeLeave = () => {}) => guard(async () => toUser(await google(beforeLeave))),
    ...(redirected && {
      redirected: () =>
        guard(async () => {
          const result = await redirected();
          return result && toUser(result.user);
        }),
    }),
    signUpWithEmail: (email, password) =>
      guard(async () => {
        const { user } = await fb.createUserWithEmailAndPassword(auth, email, password);
        await fb.sendEmailVerification(user);
        return toUser(user);
      }),
    signInWithEmail: (email, password) => guard(async () => toUser((await fb.signInWithEmailAndPassword(auth, email, password)).user)),
    resendVerification: () => guard(async () => (auth.currentUser ? fb.sendEmailVerification(auth.currentUser) : undefined)),
    reload: () =>
      guard(async () => {
        if (!auth.currentUser) return null;
        await fb.reload(auth.currentUser);
        return toUser(auth.currentUser);
      }),
    signOut: () => guard(() => fb.signOut(auth)),
    sendPasswordReset: (email) => guard(() => fb.sendPasswordResetEmail(auth, email)),
    checkResetLink: (code) => guard(() => fb.verifyPasswordResetCode(auth, code)),
    confirmPasswordReset: (code, password) => guard(() => fb.confirmPasswordReset(auth, code, password)),
    // 29 names the email: checkActionCode reads it before applyActionCode uses the code up.
    verifyEmail: (code) =>
      guard(async () => {
        const { data } = await fb.checkActionCode(auth, code);
        await fb.applyActionCode(auth, code);
        return data.email ?? '';
      }),
  };
}
