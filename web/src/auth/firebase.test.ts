// The website's wiring of the Firebase SDK, whose calls are stand-ins here: how it is started, which call signs in, and
// where the redirect's answer comes from.
import { initializeApp } from 'firebase/app';
import * as fb from 'firebase/auth';
import { config } from '@shared/config';
import { webAuth } from './firebase';

vi.mock('firebase/app', () => ({ initializeApp: vi.fn(() => 'app') }));
vi.mock('firebase/auth', () => ({
  getAuth: vi.fn(() => 'auth'),
  GoogleAuthProvider: class {
    readonly providerId = 'google.com';
  },
  signInWithPopup: vi.fn(),
  signInWithRedirect: vi.fn(() => new Promise(() => {})),
  getRedirectResult: vi.fn(),
}));

const USER = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, providerData: [{ providerId: 'google.com' }] };
const READER = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' };
const GOOGLE = new fb.GoogleAuthProvider();

/** The sign-in as a browser with this user agent starts it. */
function start(userAgent: string) {
  vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(userAgent);
  return webAuth();
}

beforeEach(() => vi.clearAllMocks());

test('Firebase is started with its default resolver: getAuth, and nothing else', () => {
  start('Macintosh');
  expect(vi.mocked(initializeApp).mock.calls).toEqual([[config.firebase]]);
  expect(vi.mocked(fb.getAuth).mock.calls).toEqual([['app']]);
});

test('a desktop signs in by popup', async () => {
  vi.mocked(fb.signInWithPopup).mockResolvedValue({ user: USER } as never);
  const beforeLeave = vi.fn();
  const signedIn = start('Macintosh').signInWithGoogle(beforeLeave);
  // Within the tap: a browser blocks a popup that comes later.
  expect(fb.signInWithPopup).toHaveBeenCalledTimes(1);
  await expect(signedIn).resolves.toEqual(READER);
  expect(vi.mocked(fb.signInWithPopup).mock.calls).toEqual([['auth', GOOGLE]]);
  expect(fb.signInWithRedirect).not.toHaveBeenCalled();
  expect(beforeLeave).not.toHaveBeenCalled();
});

test.each([
  ['a phone', 'iPhone', 0],
  ['a desktop that blocks the popup', 'Macintosh', 1],
])('%s signs in by redirect', async (_, userAgent, popups) => {
  vi.mocked(fb.signInWithPopup).mockRejectedValue(Object.assign(new Error('x'), { code: 'auth/popup-blocked' }));
  const beforeLeave = vi.fn();
  void start(userAgent).signInWithGoogle(beforeLeave);
  await vi.waitFor(() => expect(vi.mocked(fb.signInWithRedirect).mock.calls).toEqual([['auth', GOOGLE]]));
  expect(beforeLeave).toHaveBeenCalledTimes(1);
  expect(fb.signInWithPopup).toHaveBeenCalledTimes(popups);
});

test('what the redirect came back with is getRedirectResult’s, asked with the same auth', async () => {
  vi.mocked(fb.getRedirectResult).mockResolvedValueOnce({ user: USER } as never).mockResolvedValueOnce(null);
  const auth = start('iPhone');
  await expect(auth.redirected!()).resolves.toEqual(READER);
  await expect(auth.redirected!()).resolves.toBeNull();
  expect(vi.mocked(fb.getRedirectResult).mock.calls).toEqual([['auth'], ['auth']]);
});
