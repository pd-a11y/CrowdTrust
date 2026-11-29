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

export interface AuthPort {
  current(): AuthUser | null;
  onChange(listener: (user: AuthUser | null) => void): () => void;
  /** Firebase refreshes the ID token when needed; `force` after verifying the email. */
  token(force?: boolean): Promise<string | null>;
  signInWithGoogle(): Promise<AuthUser>;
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
