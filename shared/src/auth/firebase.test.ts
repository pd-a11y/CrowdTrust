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
