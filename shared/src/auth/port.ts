// Sign-in, implemented by Firebase in each app and by a fake in tests.
export interface AuthUser {
  uid: string;
  email: string;
  emailVerified: boolean;
  provider: 'password' | 'google';
}

export type AuthErrorCode = 'cancelled' | 'failed' | 'email_in_use' | 'weak_password' | 'wrong_password' | 'invalid_email';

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
  reload(): Promise<AuthUser | null>;
  signOut(): Promise<void>;
}

/** Whether this browser has shown the privacy notice and the user agreed (FR-VT-7). */
export interface ConsentStore {
  get(): Promise<boolean>;
  set(): Promise<void>;
}
