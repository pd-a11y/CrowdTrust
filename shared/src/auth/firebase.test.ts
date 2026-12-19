// The Firebase adapter: the sign-in state, which arrives a moment after the start; an error it has no name for; and
// the verification link (29, 29b), whose email is read before the code is used up.
import { authError, firebaseAuthPort, type FirebaseAuthModule } from './firebase';
import { AuthError, STATE_WAIT_MS } from './port';

function setup(check: () => Promise<{ data: { email?: string | null } }>) {
  const calls: string[] = [];
  const fb = {
    checkActionCode: async (_: unknown, code: string) => (calls.push(`check ${code}`), check()),
    applyActionCode: async (_: unknown, code: string) => void calls.push(`apply ${code}`),
  } as unknown as FirebaseAuthModule;
  return { port: firebaseAuthPort(fb, { currentUser: null, authStateReady: async () => {} }, async () => Promise.reject(new Error('unused'))), calls };
}

test('the link from 14d verifies the email and gives it, for 29 to name', async () => {
  const { port, calls } = setup(async () => ({ data: { email: 'sample.reader@example.com' } }));
  await expect(port.verifyEmail('sample-verify-code')).resolves.toBe('sample.reader@example.com');
  expect(calls).toEqual(['check sample-verify-code', 'apply sample-verify-code']);
});

test('a link that expired or was used is link_expired (29b), and nothing is applied', async () => {
  const { port, calls } = setup(async () => Promise.reject(Object.assign(new Error('used'), { code: 'auth/invalid-action-code' })));
  await expect(port.verifyEmail('old-code')).rejects.toEqual(new AuthError('link_expired'));
  expect(calls).toEqual(['check old-code']);
});

/**
 * A stand-in for the SDK's Auth as Firebase behaves: `currentUser` is null until the stored session has been read,
 * which happens when `load` is called; `fail` makes the start fail instead.
 */
function lateAuth() {
  const user = {
    uid: 'sample-google',
    email: 'sample.reader@example.com',
    emailVerified: true,
    providerData: [{ providerId: 'google.com' }],
    getIdToken: async () => 'id-token-sample-google',
  };
  let load!: () => void;
  let fail!: (e: Error) => void;
  const loaded = new Promise<void>((resolve, reject) => {
    load = resolve;
    fail = reject;
  });
  const auth = {
    currentUser: null as typeof user | null,
    authStateReady: () => loaded,
  };
  const port = firebaseAuthPort({} as FirebaseAuthModule, auth, async () => Promise.reject(new Error('unused')));
  return {
    port,
    load: () => {
      auth.currentUser = user;
      load();
    },
    fail: () => fail(new Error('indexedDB unavailable')),
  };
}

/** Whether a promise has settled by now. */
async function settled(p: Promise<unknown>) {
  let done = false;
  void p.then(() => (done = true));
  await vi.advanceTimersByTimeAsync(0);
  return done;
}

describe('the sign-in state, which Firebase has a moment after the start', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  test('ready() waits for it; then current() is the signed-in reader', async () => {
    const { port, load } = lateAuth();
    const ready = port.ready();
    expect(port.current()).toBeNull();
    expect(await settled(ready)).toBe(false);
    load();
    expect(await settled(ready)).toBe(true);
    expect(port.current()).toEqual({ uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' });
  });

  test('token() asked before it is known does not wait: null at once, then the reader’s token once it is known', async () => {
    const { port, load } = lateAuth();
    const token = port.token();
    expect(await settled(token)).toBe(true);
    await expect(token).resolves.toBeNull();
    load();
    await expect(port.token()).resolves.toBe('id-token-sample-google');
  });

  test('a state that never comes leaves the reader signed out after STATE_WAIT_MS', async () => {
    const { port } = lateAuth();
    const ready = port.ready();
    await vi.advanceTimersByTimeAsync(STATE_WAIT_MS - 1);
    expect(await settled(ready)).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    expect(await settled(ready)).toBe(true);
    expect(port.current()).toBeNull();
    await expect(port.token()).resolves.toBeNull();
  });

  test('a start that fails leaves the reader signed out, at once', async () => {
    const { port, fail } = lateAuth();
    const ready = port.ready();
    fail();
    expect(await settled(ready)).toBe(true);
    expect(port.current()).toBeNull();
    await expect(port.token()).resolves.toBeNull();
  });
});

describe('an error from Firebase', () => {
  afterEach(() => vi.restoreAllMocks());

  test('with no name here is failed for the reader, and its code alone goes to the console', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const e = Object.assign(new Error('Firebase: Error (auth/operation-not-allowed). sample.reader@example.com'), { code: 'auth/operation-not-allowed' });
    expect(authError(e)).toEqual(new AuthError('failed'));
    expect(warn.mock.calls).toEqual([['auth/operation-not-allowed']]);
  });

  test('with a name here is that name, and nothing goes to the console', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    expect(authError(Object.assign(new Error('x'), { code: 'auth/popup-closed-by-user' }))).toEqual(new AuthError('cancelled'));
    expect(authError(new Error('no code'))).toEqual(new AuthError('failed'));
    expect(warn).not.toHaveBeenCalled();
  });
});

describe('a full-page sign-in with Google', () => {
  const fbUser = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, providerData: [{ providerId: 'google.com' }], getIdToken: async () => 'id-token-sample-google' };
  const READER = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' };
  const AUTH = { currentUser: null, authStateReady: async () => {} };
  const back = (redirected?: () => Promise<{ user: typeof fbUser } | null>) => firebaseAuthPort({} as FirebaseAuthModule, AUTH, async () => fbUser, redirected);
  const code = (c: string) => Object.assign(new Error('x'), { code: c });

  afterEach(() => vi.restoreAllMocks());

  test('signInWithGoogle hands on what runs before the page leaves, and something to run when the caller has nothing', async () => {
    const google = vi.fn(async (beforeLeave: () => void) => (beforeLeave(), fbUser));
    const port = firebaseAuthPort({} as FirebaseAuthModule, AUTH, google);
    const beforeLeave = vi.fn();
    await expect(port.signInWithGoogle(beforeLeave)).resolves.toEqual(READER);
    expect(beforeLeave).toHaveBeenCalledTimes(1);
    await expect(port.signInWithGoogle()).resolves.toEqual(READER);
  });

  test('redirected() is who came back, or null', async () => {
    await expect(back(async () => ({ user: fbUser })).redirected!()).resolves.toEqual(READER);
    await expect(back(async () => null).redirected!()).resolves.toBeNull();
  });

  test.each([
    ['auth/user-cancelled', 'cancelled'],
    ['auth/redirect-cancelled-by-user', 'cancelled'],
    ['auth/network-request-failed', 'failed'],
  ] as const)('%s is %s', async (c, name) => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    await expect(back(() => Promise.reject(code(c))).redirected!()).rejects.toEqual(new AuthError(name));
  });

  test('an app whose page never leaves, as the extension, has no redirected()', () => {
    expect(back().redirected).toBeUndefined();
  });
});

/**
 * A stand-in for the SDK's listeners as Firebase calls them (notifyAuthListeners): onIdTokenChanged's with every new
 * state of the user, a reload and new tokens included, and onAuthStateChanged's only when the account changes; each is
 * called once when it is added. `verify` stands for the link in the email opened elsewhere: the server's account is
 * verified, and this page knows it at its next reload or sign-in.
 */
function listening() {
  type User = { uid: string; email: string; emailVerified: boolean; providerData: { providerId: string }[]; getIdToken(): Promise<string> };
  const account = { verified: false };
  const auth = { currentUser: null as User | null, authStateReady: async () => {} };
  const onToken = new Set<(u: User | null) => void>();
  const onAccount = new Set<(u: User | null) => void>();
  let lastUid: string | null = null;
  const notify = () => {
    onToken.forEach((next) => next(auth.currentUser));
    const uid = auth.currentUser?.uid ?? null;
    if (uid === lastUid) return;
    lastUid = uid;
    onAccount.forEach((next) => next(auth.currentUser));
  };
  const add = (listeners: Set<(u: User | null) => void>) => (_: unknown, next: (u: User | null) => void) => {
    listeners.add(next);
    next(auth.currentUser);
    return () => void listeners.delete(next);
  };
  const signIn = async () => {
    auth.currentUser = {
      uid: 'sample-email',
      email: 'sample.reader@example.com',
      emailVerified: account.verified,
      providerData: [{ providerId: 'password' }],
      getIdToken: async () => 'id-token-sample-email',
    };
    notify();
    return { user: auth.currentUser };
  };
  const fb = {
    onIdTokenChanged: add(onToken),
    onAuthStateChanged: add(onAccount),
    createUserWithEmailAndPassword: signIn,
    signInWithEmailAndPassword: signIn,
    sendEmailVerification: async () => {},
    reload: async (user: User) => {
      user.emailVerified = account.verified;
      notify();
    },
    signOut: async () => {
      auth.currentUser = null;
      notify();
    },
  } as unknown as FirebaseAuthModule;
  const port = firebaseAuthPort(fb, auth, async () => Promise.reject(new Error('unused')));
  // What the header is drawn for, each time it is told: null signed out, else whether the email is verified.
  const told: (boolean | null)[] = [];
  port.onChange((user) => told.push(user ? user.emailVerified : null));
  return { port, told, verify: () => void (account.verified = true), newTokens: notify };
}

describe('the reader as the website’s header follows them', () => {
  test('the email verified, which a reload brings with the account the same, is told: the header shows the reader signed in (14d)', async () => {
    const { port, told, verify } = listening();
    await port.signUpWithEmail('sample.reader@example.com', 'sample-password');
    verify();
    await port.reload();
    expect(told).toEqual([null, false, true]);
  });

  test('a sign-in again as the same account, verified since, is told', async () => {
    const { port, told, verify } = listening();
    await port.signUpWithEmail('sample.reader@example.com', 'sample-password');
    verify();
    await port.signInWithEmail('sample.reader@example.com', 'sample-password');
    expect(told).toEqual([null, false, true]);
  });

  test('new tokens with nothing else changed tell nothing; a sign-out is told', async () => {
    const { port, told, verify, newTokens } = listening();
    verify();
    await port.signInWithEmail('sample.reader@example.com', 'sample-password');
    newTokens();
    await port.signInWithEmail('sample.reader@example.com', 'sample-password');
    await port.signOut();
    expect(told).toEqual([null, true, null]);
  });
});
