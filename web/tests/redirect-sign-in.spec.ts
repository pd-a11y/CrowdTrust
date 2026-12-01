// Google's full-page sign-in on the website (system design 4.1.7, C.2, UC-06 in 4.3.2): the page leaves, loads again and
// sends the vote chosen before, once. The fake sign-in leaves and comes back (`ct:fake-google`, `ct:fake-redirected`,
// web/src/site.ts); which device or browser leaves is src/auth/google.test.ts's. The service's answers are the test's, not
// the mock's, which other tests vote at.
import { expect, test, type Page } from '@playwright/test';
import { b13, b13Voted, ids, pasted13, texts, user } from '../../shared/mock/fixtures';
import { ready } from './helpers';

const CORS = { 'Access-Control-Allow-Origin': '*' };
const ID = encodeURIComponent(ids.b);
const RESULT = `/result.html?post=${ID}`;
const READER = 'Bearer mock-token-sample-google';
const CANCELLED = 'Sign-in cancelled. Your vote wasn’t sent.';

const keptVote = (page: Page) => page.evaluate(() => sessionStorage.getItem('ct:vote'));
const signedInHeader = (page: Page) => page.locator('header.ct-site').getByRole('link', { name: 'Account' });

/** The result page with Google answering as `fake` says, and what the page asks the service for from now on. */
async function open(page: Page, fake: Record<string, string>) {
  const seen = { votes: [] as unknown[], consents: 0, reads: [] as (string | undefined)[], loads: 0 };
  await page.route(`**/posts/${ID}`, (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    const token = route.request().headers().authorization;
    seen.reads.push(token);
    return route.fulfill({ headers: CORS, json: b13(token !== undefined) });
  });
  await page.route('**/me', (route) => (route.request().method() === 'GET' ? route.fulfill({ headers: CORS, json: user() }) : route.fallback()));
  await page.route('**/me/consent', (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    seen.consents++;
    return route.fulfill({ headers: CORS, json: { privacy_notice_version: '1' } });
  });
  await page.route(`**/posts/${ID}/vote`, (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    seen.votes.push([route.request().headers().authorization, route.request().postDataJSON()]);
    return route.fulfill({ headers: CORS, json: { ...b13Voted(), post_id: ids.b, vote: 'real' } });
  });
  await page.goto('/');
  await page.evaluate((entries) => entries.forEach(([k, v]) => sessionStorage.setItem(k, v)), Object.entries(fake));
  await page.goto(RESULT);
  await expect(page.locator('#verdict-title')).toBeVisible();
  page.on('load', () => seen.loads++);
  seen.reads.length = 0;
  return seen;
}

/** Real, then Google, with the privacy notice agreed to on the way (27c). */
async function voteWithGoogle(page: Page) {
  await page.getByRole('button', { name: 'Real' }).click();
  await page.getByRole('button', { name: 'Continue with Google' }).click();
  await page.getByRole('button', { name: 'Agree and continue' }).click();
}

for (const [when, late] of [
  ['with the sign-in state there at once', ''],
  ['with the state arriving after the result', '1500'],
] as const) {
  test(`a vote waits through the redirect and is sent once, ${when}; another load sends nothing`, async ({ page }) => {
    const seen = await open(page, { 'ct:fake-google': 'redirect', 'ct:fake-late': late });
    await voteWithGoogle(page);
    await expect(page.getByText('You voted Real.')).toBeVisible();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(signedInHeader(page)).toBeVisible();
    expect(seen.votes).toEqual([[READER, { vote: 'real' }]]);
    expect([seen.consents, seen.loads]).toEqual([1, 1]);
    expect(await keptVote(page)).toBeNull();
    await page.reload();
    await expect(page.locator('#verdict-title')).toBeVisible();
    await expect(signedInHeader(page)).toBeVisible();
    await page.waitForTimeout(500);
    expect(seen.votes).toHaveLength(1);
    expect(await page.evaluate(() => sessionStorage.getItem('ct:fake-left'))).toBeNull();
    await expect(page.getByText(CANCELLED)).toHaveCount(0);
  });
}

test('the vote is in the tab’s storage while the page is away', async ({ page }) => {
  // The load that comes back would take it: without one, the page is still the one that left.
  await open(page, { 'ct:fake-google': 'redirect', 'ct:fake-stays': '1' });
  await voteWithGoogle(page);
  await expect.poll(() => keptVote(page)).toBe(JSON.stringify({ postId: ids.b, vote: 'real' }));
  await expect(page.getByRole('button', { name: 'Agree and continue' })).toBeDisabled();
});

test('back without a sign-in: the cancelled line, and nothing is sent, then or by another load', async ({ page }) => {
  const seen = await open(page, { 'ct:fake-google': 'redirect', 'ct:fake-redirected': 'none' });
  await voteWithGoogle(page);
  await expect(page.getByText(CANCELLED)).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(await keptVote(page)).toBeNull();
  await page.reload();
  await expect(page.locator('#verdict-title')).toBeVisible();
  await page.waitForTimeout(500);
  await expect(page.getByText(CANCELLED)).toHaveCount(0);
  expect(seen.votes).toEqual([]);
});

test('back with a failure: 14e with the vote, and Try again leaves with it again', async ({ page }) => {
  const seen = await open(page, { 'ct:fake-google': 'redirect', 'ct:fake-redirected': 'failed' });
  await voteWithGoogle(page);
  const failed = page.getByRole('dialog', { name: 'Couldn’t sign you in' });
  await expect(failed).toContainText('Your vote for Real hasn’t been sent.');
  expect(await keptVote(page)).toBeNull();
  await page.evaluate(() => sessionStorage.setItem('ct:fake-redirected', 'ok'));
  await failed.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByText('You voted Real.')).toBeVisible();
  expect(seen.votes).toEqual([[READER, { vote: 'real' }]]);
});

test('14e, closed: the vote is dropped', async ({ page }) => {
  const seen = await open(page, { 'ct:fake-google': 'redirect', 'ct:fake-redirected': 'failed' });
  await voteWithGoogle(page);
  await expect(page.getByRole('dialog', { name: 'Couldn’t sign you in' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.reload();
  await expect(page.locator('#verdict-title')).toBeVisible();
  await page.waitForTimeout(500);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(seen.votes).toEqual([]);
});

test('from the header of the result page, without a vote: signed in, the result is read with the token and nothing is sent', async ({ page }) => {
  const seen = await open(page, { 'ct:fake-google': 'redirect', 'ct:fake-late': '300' });
  await page.getByRole('link', { name: 'Sign in' }).click();
  await page.getByRole('button', { name: 'Continue with Google' }).click();
  await page.getByRole('button', { name: 'Agree and continue' }).click();
  await expect(signedInHeader(page)).toBeVisible();
  await expect(page.locator('#verdict-title')).toBeVisible();
  await expect.poll(() => seen.reads.includes(READER)).toBe(true);
  await page.waitForTimeout(500);
  expect([seen.votes, seen.consents, seen.loads]).toEqual([[], 1, 1]);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByText(CANCELLED)).toHaveCount(0);
});

test('from the header of the home: signed in, with no dialog; a failure there is 14e without a vote', async ({ page }) => {
  await page.goto('/');
  await ready(page);
  await page.evaluate(() => {
    sessionStorage.setItem('ct:fake-google', 'redirect');
    sessionStorage.setItem('ct:fake-redirected', 'failed');
  });
  await page.reload();
  await ready(page);
  await page.getByRole('link', { name: 'Sign in' }).click();
  await page.getByRole('button', { name: 'Continue with Google' }).click();
  await page.getByRole('button', { name: 'Agree and continue' }).click();
  const failed = page.getByRole('dialog', { name: 'Couldn’t sign you in' });
  await expect(failed).toBeVisible();
  await expect(failed).not.toContainText('Your vote');
  await page.evaluate(() => sessionStorage.setItem('ct:fake-redirected', 'ok'));
  await failed.getByRole('button', { name: 'Try again' }).click();
  await expect(signedInHeader(page)).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

for (const [when, waits] of [
  ['while its check is out', false],
  ['while its answer waits under the dialog', true],
] as const) {
  test(`from the header of the home, ${when}: the home that comes back checks the post again, and its result page opens, signed in`, async ({ page }) => {
    const sent: string[] = [];
    let answer!: () => void;
    const answered = new Promise<void>((r) => (answer = r));
    await page.route('**/checks', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      sent.push(route.request().postDataJSON().text);
      if (sent.length === 1) await answered;
      await route.fulfill({ headers: CORS, json: { check_id: 'chk_test', post_id: ids.pasted, status: 'done', result: pasted13() } }).catch(() => undefined);
    });
    await page.goto('/');
    await ready(page);
    await page.evaluate(() => {
      sessionStorage.setItem('ct:fake-google', 'redirect');
      localStorage.setItem('ct:privacy-agreed', '1');
    });
    await page.reload();
    await ready(page);
    await page.locator('#paste').fill(texts.buses);
    await page.getByRole('button', { name: 'Check' }).click();
    await page.getByRole('link', { name: 'Sign in' }).click();
    await expect(page.getByRole('dialog', { name: 'Sign in' })).toBeVisible();
    if (waits) {
      answer();
      await page.waitForTimeout(500);
    }
    await expect(page).toHaveURL(/\/$/);
    await page.getByRole('button', { name: 'Continue with Google' }).click();
    await expect(page).toHaveURL(/\/result\.html\?post=text%3A/);
    answer();
    await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
    await expect(signedInHeader(page)).toBeVisible();
    expect(sent).toEqual([texts.buses, texts.buses]);
    // Taken once: the next visit of the home checks nothing.
    await page.goto('/');
    await ready(page);
    await expect(page.locator('#paste')).toHaveValue('');
    expect(sent).toHaveLength(2);
  });
}

test('a vote held for another post is dropped, not sent', async ({ page }) => {
  const seen = await open(page, {});
  await page.evaluate((id) => {
    sessionStorage.setItem('ct:vote', JSON.stringify({ postId: id, vote: 'real' }));
    sessionStorage.setItem('ct:fake-left', '1');
  }, ids.d);
  await page.reload();
  await expect(signedInHeader(page)).toBeVisible();
  await expect(page.locator('#verdict-title')).toBeVisible();
  await page.waitForTimeout(500);
  expect(seen.votes).toEqual([]);
  expect(await keptVote(page)).toBeNull();
});

test('another page of the site takes the vote away: the result’s next load has none to send', async ({ page }) => {
  const seen = await open(page, {});
  await page.evaluate((id) => sessionStorage.setItem('ct:vote', JSON.stringify({ postId: id, vote: 'real' })), ids.b);
  await page.goto('/how-it-works.html');
  await ready(page);
  expect(await keptVote(page)).toBeNull();
  await page.evaluate(() => sessionStorage.setItem('ct:fake-left', '1'));
  await page.goto(RESULT);
  await expect(signedInHeader(page)).toBeVisible();
  await expect(page.locator('#verdict-title')).toBeVisible();
  await page.waitForTimeout(500);
  expect(seen.votes).toEqual([]);
});

test('a failure on a page without a result is 14e at once, without the vote that was held', async ({ page }) => {
  await open(page, { 'ct:fake-redirected': 'failed' });
  await page.evaluate((id) => {
    sessionStorage.setItem('ct:vote', JSON.stringify({ postId: id, vote: 'real' }));
    sessionStorage.setItem('ct:fake-left', '1');
  }, ids.b);
  await page.goto('/');
  const failed = page.getByRole('dialog', { name: 'Couldn’t sign you in' });
  await expect(failed).toBeVisible();
  await expect(failed).not.toContainText('Your vote');
  expect(await keptVote(page)).toBeNull();
});

test('by popup, as on a desktop: the page does not load again, nothing is kept, and the vote is sent once', async ({ page }) => {
  const seen = await open(page, {});
  await page.evaluate(() => {
    const set = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (key === 'ct:vote') document.documentElement.dataset.kept = value;
      set.call(this, key, value);
    };
  });
  await voteWithGoogle(page);
  await expect(page.getByText('You voted Real.')).toBeVisible();
  expect(seen.votes).toEqual([[READER, { vote: 'real' }]]);
  expect(seen.loads).toBe(0);
  expect(await page.evaluate(() => document.documentElement.dataset.kept ?? null)).toBeNull();
});

test('a page that left, brought back from the browser’s cache, is loaded again and shows the cancelled line', async ({ page }) => {
  // The page stays, as the one in the cache does: its button busy, its vote in the tab's storage.
  const seen = await open(page, { 'ct:fake-google': 'redirect', 'ct:fake-redirected': 'none', 'ct:fake-stays': '1' });
  await voteWithGoogle(page);
  const agree = page.getByRole('button', { name: 'Agree and continue' });
  await expect(agree).toBeDisabled();
  await expect.poll(() => keptVote(page)).not.toBeNull();
  await page.evaluate(() => dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })));
  await expect(page.getByText(CANCELLED)).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(seen.votes).toEqual([]);
});

test('a page that never left is not loaded again when the browser brings it back', async ({ page }) => {
  const seen = await open(page, {});
  await page.evaluate(() => dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })));
  await page.waitForTimeout(500);
  expect(seen.loads).toBe(0);
});
