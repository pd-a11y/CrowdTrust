// Test and mock sign-in (VITE_AUTH_MODE=fake). Tokens are accepted only by shared/mock.
import { AuthError, settle, type AuthPort, type AuthUser } from './port';

export interface FakeOptions {
  google?: 'ok' | 'cancelled' | 'failed';
  /** Email accounts verify on the next reload. */
  verifyOnReload?: boolean;
  /** Keeps the user across page loads on the website. */
  storage?: Storage;
  /** The user already signed in when the page starts, where `storage` holds none. */
  user?: AuthUser;
  /**
   * The state arrives this many milliseconds after the start, as Firebase's does: until then `current()` is null and
   * `token()` gives null. Without it the state is there at once.
   */
  late?: number;
  /** The start throws, as Firebase's can when the browser refuses its storage. */
  broken?: boolean;
}

const KEY = 'ct:fake-user';

export function fakeAuth(options: FakeOptions = {}): AuthPort & { options: FakeOptions } {
  if (options.broken) throw new Error('The sign-in could not start');
  const stored = (options.storage ? (JSON.parse(options.storage.getItem(KEY) ?? 'null') as AuthUser | null) : null) ?? options.user ?? null;
  let user: AuthUser | null = options.late === undefined ? stored : null;
  const listeners = new Set<(u: AuthUser | null) => void>();
  let arrived = options.late === undefined;
  const set = (next: AuthUser | null) => {
    arrived = true;
    user = next;
    if (next) options.storage?.setItem(KEY, JSON.stringify(next));
    else options.storage?.removeItem(KEY);
    listeners.forEach((l) => l(user));
    return next;
  };
  const opts: FakeOptions = { google: 'ok', verifyOnReload: true, ...options };
  // The state comes even after the page stopped waiting for it (STATE_WAIT_MS), as Firebase's does; a sign-in or a
  // sign-out before it is the newer state and stays.
  const known =
    options.late === undefined
      ? Promise.resolve()
      : settle(
          new Promise<void>((resolve) =>
            setTimeout(() => {
              if (!arrived) {
                arrived = true;
                user = stored;
                listeners.forEach((l) => l(user));
              }
              resolve();
            }, options.late),
          ),
        );
  return {
    options: opts,
    ready: () => known,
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
