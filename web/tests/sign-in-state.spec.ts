// The sign-in state arrives a moment after the page starts, as Firebase's does (`ct:fake-late`, web/src/site.ts).
// Account (26) and Needs votes (24) wait for it before their gate: a verified reader stays, a reader signed out or not
// verified goes home. No other page waits: the result page's first request goes without the token, and once the state
// is known the result is read again with the reader's token, once. A start that throws (`ct:fake-broken`) leaves a page
// that works, signed out.
import { expect, test, type Page, type Request } from '@playwright/test';
import { ready } from './helpers';

const READER = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' };
/** Longer than STATE_WAIT_MS (shared/src/auth/port.ts): the page stops waiting first. */
const NEVER = 60_000;
const RESULT = `/result.html?post=${encodeURIComponent('x:1845000000000000000')}`;

/**
 * The next page loads with this reader stored, or none, and the state arrives `late` ms after the start. The home, whose
 * storage it is, is left again: it reads its example, the same post, a moment after it has loaded, and a test that counts
 * the reads of its own page must not count that one.
 */
async function stored(page: Page, user: object | null, late: number, broken = false) {
  await page.goto('/');
  await page.evaluate(
    ([u, l, b]) => {
      if (u) sessionStorage.setItem('ct:fake-user', u);
      else sessionStorage.removeItem('ct:fake-user');
      sessionStorage.setItem('ct:fake-late', l);
      if (b) sessionStorage.setItem('ct:fake-broken', '');
      else sessionStorage.removeItem('ct:fake-broken');
    },
    [user && JSON.stringify(user), String(late), broken] as const,
  );
  await page.goto('about:blank');
}

/** A request for GET /posts/{id} (or its CORS preflight) to the API, the mock. */
const isPostRead = (url: URL) => url.origin === 'http://localhost:4010' && /\/posts\/[^/]+$/.test(url.pathname);

/** GET /posts/{id} to the API (the mock), from now on. */
function postReads(page: Page) {
  const seen: Request[] = [];
  page.on('request', (r) => {
    if (r.method() === 'GET' && isPostRead(new URL(r.url()))) seen.push(r);
  });
  return seen;
}

/**
 * The reads of the post with the token, or without it, wait until the test calls the function given back; a preflight
 * and the other reads go on to the mock. `answer` changes what the held read answers.
 */
async function holdPostReads(page: Page, withToken: boolean, answer?: (result: Record<string, unknown>) => unknown) {
  let release!: () => void;
  const released = new Promise<void>((r) => (release = r));
  await page.route(isPostRead, async (route) => {
    const request = route.request();
    if (request.method() !== 'GET' || (request.headers().authorization !== undefined) !== withToken) return route.fallback();
    await released;
    if (!answer) return route.fallback();
    const response = await route.fetch();
    await route.fulfill({ response, json: answer((await response.json()) as Record<string, unknown>) });
  });
  return release;
}

/** The answer of a reader who voted Real on the post: the page shows "You voted Real." for it alone. */
const votedReal = (result: Record<string, unknown>) => ({
  ...result,
  crowd: { ...(result.crowd as object), can_vote: false, user_vote: 'real', cannot_vote_reason: 'already_voted' },
});

test('26: a verified reader whose state arrives late sees the account page', async ({ page }) => {
  await stored(page, READER, 400);
  await page.goto('/account.html');
  await expect(page.getByRole('heading', { level: 1, name: 'Account' })).toBeVisible();
  await expect(page.locator('.ct-account__email')).toHaveText(READER.email);
  await expect(page).toHaveURL(/\/account\.html$/);
});

test('24: a verified reader whose state arrives late sees Needs votes', async ({ page }) => {
  await stored(page, READER, 400);
  await page.goto('/needs-votes.html');
  await expect(page.locator('.ct-needs__row')).toHaveCount(4);
  await expect(page).toHaveURL(/\/needs-votes\.html$/);
});

for (const [who, user] of [
  ['signed out', null],
  ['with the email not verified', { ...READER, uid: 'sample-email', emailVerified: false, provider: 'password' }],
] as const) {
  for (const path of ['/account.html', '/needs-votes.html']) {
    test(`${who}, with the state late, ${path} goes home`, async ({ page }) => {
      await stored(page, user, 400);
      await page.goto(path);
      await expect(page).toHaveURL(/\/$/);
    });
  }
}

test('22: the state arriving after the result is shown: the first request goes without the token, then the result is read again with it, once', async ({ page }) => {
  // Late enough for the first read to be answered and drawn on a slow machine, and before the page stops waiting (10 s).
  await stored(page, READER, 5000);
  const reads = postReads(page);
  await page.goto(RESULT);
  await expect(page.locator('#verdict-title')).toBeVisible();
  // The order this test is about: the result is shown while the header still offers Sign in, the state not yet known.
  await expect(page.locator('header.ct-site').getByRole('link', { name: 'Sign in' })).toBeVisible();
  expect(reads).toHaveLength(1);
  expect(reads[0]!.headers().authorization).toBeUndefined();
  await expect.poll(() => reads.length, { timeout: 10_000 }).toBe(2);
  expect(reads[1]!.headers().authorization).toBe('Bearer mock-token-sample-google');
  await page.waitForTimeout(1000);
  expect(reads).toHaveLength(2);
});

test('22: the state arriving before the result is shown: that result is read again with the token, once', async ({ page }) => {
  // The first read's answer is held until the header shows the reader signed in, so the state is surely known first.
  await stored(page, READER, 50);
  const release = await holdPostReads(page, false);
  const reads = postReads(page);
  await page.goto(RESULT);
  await expect(page.locator('header.ct-site').getByRole('link', { name: 'Account' })).toBeVisible();
  await expect(page.locator('#verdict-title')).toHaveCount(0);
  expect(reads).toHaveLength(1);
  expect(reads[0]!.headers().authorization).toBeUndefined();
  release();
  await expect.poll(() => reads.length, { timeout: 10_000 }).toBe(2);
  expect(reads[1]!.headers().authorization).toBe('Bearer mock-token-sample-google');
  await expect(page.locator('#verdict-title')).toBeVisible();
  await page.waitForTimeout(1000);
  expect(reads).toHaveLength(2);
});

test('22e: the state arriving while How this score was built is open: the words stay, and after Close the result read with the token is on the page', async ({ page }) => {
  // The read with the token is held until the words are shown, and answers as for a reader who voted Real, so the page
  // shows which of the two reads it has drawn.
  await stored(page, READER, 400);
  const release = await holdPostReads(page, true, votedReal);
  const reads = postReads(page);
  await page.goto(RESULT);
  await expect(page.locator('#verdict-title')).toBeVisible();
  await page.getByRole('link', { name: 'How this score was built' }).click();
  const built = page.getByRole('dialog', { name: 'How this score was built' });
  await built.getByRole('button', { name: 'Which words mattered' }).click();
  const words = page.locator('#words .ct-word__text');
  await expect(words.first()).toHaveText('council');
  await expect.poll(() => reads.length, { timeout: 10_000 }).toBe(2);
  expect(reads[1]!.headers().authorization).toBe('Bearer mock-token-sample-google');
  const answered = page.waitForResponse((r) => r.request().method() === 'GET' && isPostRead(new URL(r.url())) && r.request().headers().authorization !== undefined);
  release();
  await answered;
  await page.waitForTimeout(500);
  await expect(built).toBeVisible();
  await expect(words.first()).toHaveText('council');
  await expect(page.getByText('You voted Real.')).toHaveCount(0);
  await built.getByRole('button', { name: 'Close' }).click();
  await expect(built).toHaveCount(0);
  await expect(page.getByText('You voted Real.')).toBeVisible();
  expect(reads).toHaveLength(2);
});

test('22: a reader signed out, with the state late, causes no second request', async ({ page }) => {
  await stored(page, null, 400);
  const reads = postReads(page);
  await page.goto(RESULT);
  await expect(page.locator('#verdict-title')).toBeVisible();
  await page.waitForTimeout(1500);
  expect(reads).toHaveLength(1);
  expect(reads[0]!.headers().authorization).toBeUndefined();
});

test('a state that never comes in time leaves the page working, signed out, with no second request, and account goes home', async ({ page }) => {
  test.setTimeout(90_000);
  await stored(page, READER, NEVER);
  const reads = postReads(page);
  await page.goto(RESULT);
  await expect(page.locator('#verdict-title')).toBeVisible();
  await expect(page.locator('header.ct-site').getByRole('link', { name: 'Sign in' })).toBeVisible();
  // STATE_WAIT_MS (10 s) and a little more.
  await page.waitForTimeout(11_000);
  expect(reads).toHaveLength(1);
  await page.goto('/account.html');
  await expect(page).toHaveURL(/\/$/, { timeout: 20_000 });
});

test('a start of the sign-in that throws leaves the page working, signed out, and account goes home', async ({ page }) => {
  await stored(page, READER, 0, true);
  await page.goto('/');
  await ready(page);
  await expect(page.locator('header.ct-site').getByRole('link', { name: 'Sign in' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Check' })).toBeVisible();
  await page.goto('/account.html');
  await expect(page).toHaveURL(/\/$/);
});
