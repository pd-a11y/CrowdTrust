// Sign-in, implemented by Firebase in each app and by a fake in tests.
export interface AuthUser {
  uid: string;
  email: string;
  emailVerified: boolean;
  provider: 'password' | 'google';
}

export type AuthErrorCode = 'cancelled' | 'failed' | 'email_in_use' | 'weak_password' | 'wrong_password' | 'invalid_email' | 'link_expired';

export class AuthError extends Error {
  constructor(readonly code: AuthErrorCode) {
    super(code);
    this.name = 'AuthError';
  }
}

/**
 * How long the sign-in state is waited for at most: by the two pages for a signed-in reader (account, Needs votes),
 * and by the flow, which asks for the open result again with the token once the state is known. Firebase reads the
 * stored session a moment after the start; on a phone and on Safari it first loads Google's sign-in frame, and for a
 * stored user it checks the account with Google before it gives it, so on a slow link the state can take several round
 * trips. A state that takes longer than this, or never comes, leaves the reader signed out, and the header follows
 * when it does come (onChange).
 */
export const STATE_WAIT_MS = 10_000;

/** Settles when `known` does, resolved or rejected, or after `ms`, whichever is first; never rejects. */
export function settle(known: Promise<unknown>, ms = STATE_WAIT_MS): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    const done = () => {
      clearTimeout(timer);
      resolve();
    };
    known.then(done, done);
  });
}

export interface AuthPort {
  /**
   * Settles once the sign-in state is known, or once STATE_WAIT_MS has passed; never rejects. Until then `current()`
   * is null even for a reader who is signed in: what cannot decide without the state waits for it.
   */
  ready(): Promise<void>;
  current(): AuthUser | null;
  /** Called when the reader, or what is known of them, changes: a sign-in or a sign-out, and the email's verification. */
  onChange(listener: (user: AuthUser | null) => void): () => void;
  /**
   * The state as it is, without waiting for `ready()`: null while it is not known. Firebase refreshes the ID token
   * when needed; `force` after verifying the email.
   */
  token(force?: boolean): Promise<string | null>;
  /**
   * On the website the sign-in can be a full-page redirect (system design 4.1.7): `beforeLeave` runs right before the
   * page leaves, and the promise then never settles; `redirected()` on the next page load has the answer. A redirect
   * that fails to start rejects, after `beforeLeave`; one whose `beforeLeave` throws is not asked for, and rejects. In
   * the extension `beforeLeave` is never called.
   */
  signInWithGoogle(beforeLeave?: () => void): Promise<AuthUser>;
  /**
   * Who a full-page sign-in with Google came back with on this page load; null when there was none, or the reader came
   * back without signing in. Rejects with an AuthError. Asked once a load: Firebase gives its answer to the first
   * caller only. The extension has none.
   */
  redirected?(): Promise<AuthUser | null>;
  signUpWithEmail(email: string, password: string): Promise<AuthUser>;
  signInWithEmail(email: string, password: string): Promise<AuthUser>;
  resendVerification(): Promise<void>;
  /** 14g: sends the link that opens 28 on the website. */
  sendPasswordReset(email: string): Promise<void>;
  /** 28: the email the link is for; `link_expired` when it is old or used (28c). */
  checkResetLink(code: string): Promise<string>;
  confirmPasswordReset(code: string, password: string): Promise<void>;
  /** The link from 14d, when it opens the website: verifies the email and gives it (29); `link_expired` when the link is old or used (29b). */
  verifyEmail(code: string): Promise<string>;
  reload(): Promise<AuthUser | null>;
  signOut(): Promise<void>;
}

/** A reader who stays signed out: every sign-in fails as Google not reached would (14e). */
export function signedOutAuth(): AuthPort {
  const failed = async (): Promise<never> => {
    throw new AuthError('failed');
  };
  return {
    ready: async () => {},
    current: () => null,
    onChange: () => () => {},
    token: async () => null,
    signInWithGoogle: failed,
    redirected: async () => null,
    signUpWithEmail: failed,
    signInWithEmail: failed,
    resendVerification: failed,
    sendPasswordReset: failed,
    checkResetLink: failed,
    confirmPasswordReset: failed,
    verifyEmail: failed,
    reload: async () => null,
    signOut: async () => {},
  };
}

/** The app's sign-in; a start that throws, or whose module fails to load, leaves the page working with a reader signed out. */
export async function startAuth(make: () => AuthPort | Promise<AuthPort>): Promise<AuthPort> {
  try {
    return await make();
  } catch {
    return signedOutAuth();
  }
}

/**
 * The version of the privacy notice this build shows (14b). The server's `PRIVACY_NOTICE_VERSION` names the same one:
 * change both when the notice's text changes.
 */
export const NOTICE_VERSION = '1';

/**
 * The version of the privacy notice this browser showed and the user agreed to, or null (FR-VT-7, system design 4.1.7).
 * The flow sends it to `POST /me/consent` right after sign-in, since the notice comes before the server knows the user.
 */
export interface ConsentStore {
  get(): Promise<string | null>;
  set(version: string): Promise<void>;
}
