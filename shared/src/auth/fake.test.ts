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
