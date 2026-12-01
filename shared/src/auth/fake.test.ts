// The fake sign-in: its state is there at once, unless `late` makes it arrive as Firebase's does.
import { fakeAuth } from './fake';
import { STATE_WAIT_MS, type AuthUser } from './port';

const READER: AuthUser = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' };

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

test('by default the state is there at once', async () => {
  const auth = fakeAuth({ user: READER });
  expect(auth.current()).toEqual(READER);
  await expect(auth.ready()).resolves.toBeUndefined();
  await expect(auth.token()).resolves.toBe('mock-token-sample-google');
});

test('with late, current() and token() are signed out until the state arrives, without waiting for it', async () => {
  const auth = fakeAuth({ user: READER, late: 300 });
  const seen: (AuthUser | null)[] = [];
  auth.onChange((u) => seen.push(u));
  expect(auth.current()).toBeNull();
  await expect(auth.token()).resolves.toBeNull();
  await vi.advanceTimersByTimeAsync(300);
  expect(auth.current()).toEqual(READER);
  expect(seen).toEqual([READER]);
  await expect(auth.token()).resolves.toBe('mock-token-sample-google');
});

test('a state later than STATE_WAIT_MS leaves ready() settled and the reader signed out until it comes, then onChange says so', async () => {
  const auth = fakeAuth({ user: READER, late: STATE_WAIT_MS * 2 });
  const seen: (AuthUser | null)[] = [];
  auth.onChange((u) => seen.push(u));
  let ready = false;
  void auth.ready().then(() => (ready = true));
  await vi.advanceTimersByTimeAsync(STATE_WAIT_MS);
  expect(ready).toBe(true);
  expect(auth.current()).toBeNull();
  await vi.advanceTimersByTimeAsync(STATE_WAIT_MS);
  expect(seen).toEqual([READER]);
});

test('a sign-out before the state arrives stays', async () => {
  const auth = fakeAuth({ user: READER, late: 300 });
  await auth.signOut();
  await vi.advanceTimersByTimeAsync(300);
  expect(auth.current()).toBeNull();
});

test('broken makes the start throw', () => {
  expect(() => fakeAuth({ broken: true })).toThrow();
});

describe('a full-page sign-in (`redirect`)', () => {
  const page = (options: Parameters<typeof fakeAuth>[0] = {}) => fakeAuth({ storage: sessionStorage, google: 'redirect', ...options });
  beforeEach(() => sessionStorage.clear());

  /** Google is pressed on a page that then loads again. */
  async function leave(options: Parameters<typeof fakeAuth>[0] = {}) {
    const did: string[] = [];
    const auth = page({ reload: () => did.push('reload'), ...options });
    let settled = false;
    void auth.signInWithGoogle(() => did.push(`beforeLeave, left ${sessionStorage.getItem('ct:fake-left')}`)).finally(() => (settled = true));
    await vi.advanceTimersByTimeAsync(1000);
    expect(did).toEqual(['beforeLeave, left null', 'reload']);
    expect([settled, auth.current()]).toEqual([false, null]);
  }

  test('calls beforeLeave, loads the page again, and that load gives the reader once, signed in', async () => {
    await leave();
    const auth = page();
    expect(auth.current()).toEqual(READER);
    await expect(auth.redirected!()).resolves.toEqual(READER);
    await expect(auth.redirected!()).resolves.toBeNull();
    const again = page();
    await expect(again.redirected!()).resolves.toBeNull();
    expect(again.current()).toEqual(READER);
  });

  test('its answer comes with a late state, not before it', async () => {
    await leave();
    const auth = page({ late: 300 });
    let answered = false;
    void auth.redirected!().then(() => (answered = true));
    await vi.advanceTimersByTimeAsync(299);
    expect([answered, auth.current()]).toEqual([false, null]);
    await vi.advanceTimersByTimeAsync(1);
    expect([answered, auth.current()]).toEqual([true, READER]);
  });

  test('can come back without a sign-in, or with a failure', async () => {
    await leave();
    const none = page({ redirected: 'none' });
    await expect(none.redirected!()).resolves.toBeNull();
    expect(none.current()).toBeNull();
    await leave();
    await expect(page({ redirected: 'failed' }).redirected!()).rejects.toThrow('failed');
  });

  test('a page that did not leave has no answer', async () => {
    await expect(page({ redirected: 'failed' }).redirected!()).resolves.toBeNull();
    expect(page().current()).toBeNull();
  });
});
