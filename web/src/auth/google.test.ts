// How the website signs in with Google (system design 4.1.7, C.2), with stand-ins for the SDK's two calls.
import { googleSignIn, isPhone, reloadOnReturn } from './google';

const USER = { uid: 'sample-google' };

function setup(phone: boolean, popup: () => Promise<{ user: typeof USER }>) {
  const did: string[] = [];
  const google = googleSignIn(
    {
      popup: () => (did.push('popup'), popup()),
      redirect: () => (did.push('redirect'), new Promise<never>(() => {})),
    },
    phone,
  );
  let settled = false;
  const beforeLeave = () => void did.push('beforeLeave');
  return { did, google, start: () => google(beforeLeave).finally(() => (settled = true)), settled: () => settled };
}
const refused = (code: string) => () => Promise.reject(Object.assign(new Error('x'), { code }));
const turn = () => new Promise((r) => setTimeout(r, 0));

test('on a phone: beforeLeave, then the redirect, no popup, and no answer', async () => {
  const { did, start, settled } = setup(true, async () => ({ user: USER }));
  void start();
  await turn();
  expect(did).toEqual(['beforeLeave', 'redirect']);
  expect(settled()).toBe(false);
});

test('elsewhere: the popup, asked for within the tap, and nothing before a page leaves', async () => {
  const { did, start } = setup(false, async () => ({ user: USER }));
  const signedIn = start();
  expect(did).toEqual(['popup']);
  await expect(signedIn).resolves.toBe(USER);
  expect(did).toEqual(['popup']);
});

test('elsewhere, the popup blocked: beforeLeave, then the redirect', async () => {
  const { did, start, settled } = setup(false, refused('auth/popup-blocked'));
  void start();
  await turn();
  expect(did).toEqual(['popup', 'beforeLeave', 'redirect']);
  expect(settled()).toBe(false);
});

test.each(['auth/popup-closed-by-user', 'auth/cancelled-popup-request', 'auth/network-request-failed', 'auth/operation-not-supported-in-this-environment'])(
  'elsewhere, %s is the caller’s, with no redirect',
  async (code) => {
    const { did, start } = setup(false, refused(code));
    await expect(start()).rejects.toMatchObject({ code });
    expect(did).toEqual(['popup']);
  },
);

test('an error without a code is the caller’s too', async () => {
  const { did, start } = setup(false, () => Promise.reject(null));
  await expect(start()).rejects.toBeNull();
  expect(did).toEqual(['popup']);
});

test('a redirect that fails to start is the caller’s', async () => {
  const google = googleSignIn({ popup: async () => ({ user: USER }), redirect: refused('auth/unauthorized-domain') }, true);
  await expect(google(() => {})).rejects.toMatchObject({ code: 'auth/unauthorized-domain' });
});

test.each([
  ['on a phone', true, []],
  ['elsewhere, the popup blocked', false, ['popup']],
])('%s, a beforeLeave that throws keeps the page: no redirect, and its error is the caller’s', async (_, phone, before) => {
  const { did, google } = setup(phone, refused('auth/popup-blocked'));
  const stay = new Error('stay');
  const beforeLeave = () => {
    throw stay;
  };
  await expect(google(beforeLeave)).rejects.toBe(stay);
  expect(did).toEqual(before);
});

const UA = {
  iPhone: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1',
  'Chrome on an iPhone': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/140.0.0.0 Mobile/15E148 Safari/604.1',
  iPod: 'Mozilla/5.0 (iPod touch; CPU iPhone OS 15_8 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/15.6 Mobile/15E148 Safari/604.1',
  'old iPod': 'Mozilla/5.0 (iPod; U; CPU like Mac OS X; en) AppleWebKit/420.1 (KHTML, like Gecko) Version/3.0 Mobile/3A101a Safari/419.3',
  'Android phone': 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36',
  'Firefox on an Android phone': 'Mozilla/5.0 (Android 15; Mobile; rv:140.0) Gecko/140.0 Firefox/140.0',
};
const NOT = {
  'Android tablet': 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36',
  'Firefox on an Android tablet': 'Mozilla/5.0 (Android 15; Tablet; rv:140.0) Gecko/140.0 Firefox/140.0',
  iPad: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Safari/605.1.15',
  'iPad that asks for the mobile site': 'Mozilla/5.0 (iPad; CPU OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1',
  'Chrome on Windows': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36',
  'Safari on a Mac': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Safari/605.1.15',
  'Firefox on Linux': 'Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0',
};
test.each(Object.entries(UA))('%s is a phone', (_, ua) => expect(isPhone(ua)).toBe(true));
test.each(Object.entries(NOT))('%s is not a phone', (_, ua) => expect(isPhone(ua)).toBe(false));

test.each([
  ['a page back from the cache that left for a redirect is loaded again', true, true, 1],
  ['not one that never left', true, false, 0],
  ['nor one that loads anew', false, true, 0],
])('%s', (_, persisted, away, times) => {
  const reload = vi.fn();
  // Asked for when the page comes back: it leaves after the start.
  const flow = { away: false };
  reloadOnReturn(flow, reload);
  flow.away = away;
  dispatchEvent(Object.assign(new Event('pageshow'), { persisted }));
  expect(reload).toHaveBeenCalledTimes(times);
});
