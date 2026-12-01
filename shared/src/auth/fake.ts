// Test and mock sign-in (VITE_AUTH_MODE=fake). Tokens are accepted only by shared/mock.
import { AuthError, settle, type AuthPort, type AuthUser } from './port';

export interface FakeOptions {
  /** `redirect` leaves the page as a full-page sign-in does, and loads it again (the website; it needs `storage`). */
  google?: 'ok' | 'cancelled' | 'failed' | 'redirect';
  /** What the page comes back with after a `redirect`: signed in, without signing in, or with an error. */
  redirected?: 'ok' | 'none' | 'failed';
  /** Loads the page again for a `redirect`. */
  reload?: () => void;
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
/** The page has left for a `redirect`; the next load answers it. */
const LEFT = 'ct:fake-left';
const GOOGLE: AuthUser = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' };

export function fakeAuth(options: FakeOptions = {}): AuthPort & { options: FakeOptions } {
  if (options.broken) throw new Error('The sign-in could not start');
  let came = options.storage?.getItem(LEFT) ? (options.redirected ?? 'ok') : 'none';
  options.storage?.removeItem(LEFT);
  // The state of a page that comes back signed in has the reader, as Firebase's does.
  if (came === 'ok') options.storage?.setItem(KEY, JSON.stringify(GOOGLE));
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
  const arrival =
    options.late === undefined
      ? Promise.resolve()
      : new Promise<void>((resolve) =>
          setTimeout(() => {
            if (!arrived) {
              arrived = true;
              user = stored;
              listeners.forEach((l) => l(user));
            }
            resolve();
          }, options.late),
        );
  const known = options.late === undefined ? arrival : settle(arrival);
  return {
    options: opts,
    ready: () => known,
    current: () => user,
    onChange(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    token: async () => (user ? `mock-token-${user.uid}` : null),
    async signInWithGoogle(beforeLeave) {
      if (opts.google === 'redirect') {
        beforeLeave?.();
        opts.storage?.setItem(LEFT, '1');
        (opts.reload ?? (() => location.reload()))();
        return new Promise<never>(() => {});
      }
      if (opts.google !== 'ok') throw new AuthError(opts.google ?? 'failed');
      return set(GOOGLE)!;
    },
    // Once, and not before the state is known, as Firebase's.
    async redirected() {
      const answer = came;
      came = 'none';
      await arrival;
      if (answer === 'failed') throw new AuthError('failed');
      return answer === 'ok' ? GOOGLE : null;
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
