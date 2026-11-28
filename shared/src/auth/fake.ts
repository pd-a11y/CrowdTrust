// Test and mock sign-in (VITE_AUTH_MODE=fake). Tokens are accepted only by shared/mock.
import { AuthError, type AuthPort, type AuthUser } from './port';

export interface FakeOptions {
  google?: 'ok' | 'cancelled' | 'failed';
  /** Email accounts verify on the next reload. */
  verifyOnReload?: boolean;
  /** Keeps the user across page loads on the website. */
  storage?: Storage;
}

const KEY = 'ct:fake-user';

export function fakeAuth(options: FakeOptions = {}): AuthPort & { options: FakeOptions } {
  let user: AuthUser | null = options.storage ? (JSON.parse(options.storage.getItem(KEY) ?? 'null') as AuthUser | null) : null;
  const listeners = new Set<(u: AuthUser | null) => void>();
  const set = (next: AuthUser | null) => {
    user = next;
    if (next) options.storage?.setItem(KEY, JSON.stringify(next));
    else options.storage?.removeItem(KEY);
    listeners.forEach((l) => l(user));
    return next;
  };
  const opts: FakeOptions = { google: 'ok', verifyOnReload: true, ...options };
  return {
    options: opts,
    current: () => user,
    onChange(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    token: async () => (user ? `mock-token-${user.uid}` : null),
    async signInWithGoogle() {
      if (opts.google !== 'ok') throw new AuthError(opts.google ?? 'failed');
      return set({ uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' })!;
    },
    async signUpWithEmail(email) {
      return set({ uid: 'sample-email', email, emailVerified: false, provider: 'password' })!;
    },
    async signInWithEmail(email) {
      return set({ uid: 'sample-email', email, emailVerified: true, provider: 'password' })!;
    },
    async resendVerification() {},
    async sendPasswordReset() {},
    async checkResetLink(code) {
      if (code !== 'sample-reset-code') throw new AuthError('link_expired');
      return 'sample.reader@example.com';
    },
    async verifyEmail(code) {
      if (code !== 'sample-verify-code') throw new AuthError('link_expired');
      return 'sample.reader@example.com';
    },
    async confirmPasswordReset(code, password) {
      if (code !== 'sample-reset-code') throw new AuthError('link_expired');
      if (password.length < 8) throw new AuthError('weak_password');
    },
    async reload() {
      if (user && opts.verifyOnReload) set({ ...user, emailVerified: true });
      return user;
    },
    async signOut() {
      set(null);
    },
  };
}
