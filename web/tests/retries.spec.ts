// The client's own retries, how long it polls, and the vote buttons (system design 4.1.3, 4.3.2, B.4, B.5), on the website.
// page.route plays the service and the hosting platform, and the page's clock the waits, so no test waits for a timer.
import { expect, test, type Page, type Route } from '@playwright/test';
import { b13, b13Voted, ids, texts, user } from '../../shared/mock/fixtures';
import { checksSent, clockUntil } from './helpers';

const box = (page: Page) => page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' });
const checking = (page: Page) => page.getByRole('heading', { name: 'Checking this post…' });
const alert = (page: Page) => page.getByRole('alert');
const CORS = { 'Access-Control-Allow-Origin': '*' };
const BUSY = 'CrowdTrust is busy right now. Your text is kept. Try again in a moment.';
const VERDICT = 'Trust Index 54 out of 100: Uncertain';

/** The nth POST /checks gets the nth answer, and any after them the last; a preflight goes on to the mock. */
async function answers(page: Page, ...list: ((route: Route) => Promise<unknown>)[]) {
  let n = 0;
  await page.route('**/checks', (route) => (route.request().method() === 'POST' ? list[Math.min(n++, list.length - 1)]!(route) : route.fallback()));
}
const toTheMock = (route: Route) => route.continue();
const busy = (retryAfter: number) => (route: Route) =>
  route.fulfill({ status: 503, headers: CORS, json: { code: 'service_unavailable', message: 'Test.', reason: null, retry_after: retryAfter } });
/**
 * The hosting platform's own 429: no Error object and no CORS headers, so the page is told of no answer. Playwright adds
 * the headers to an answer that has none, so this one names another origin.
 */
const refused = (route: Route) => route.fulfill({ status: 429, headers: { 'Access-Control-Allow-Origin': 'https://platform.invalid' }, body: '' });
/** An answer without an Error object that the page may read. */
const refusedInSight = (route: Route) => route.fulfill({ status: 503, headers: CORS, body: '' });

async function check(page: Page) {
  await page.goto('/');
  await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
  await box(page).fill(texts.buses);
  await page.getByRole('button', { name: 'Check' }).click();
}

test('a busy service (503 with retry_after 1): the result comes without the reader doing anything', async ({ page }) => {
  await page.clock.install();
  const sent = checksSent(page);
  await answers(page, busy(1), toTheMock);
  await check(page);
  await clockUntil(page, () => expect(page.locator('#verdict-title')).toHaveText(VERDICT, { timeout: 100 }));
  expect(sent).toHaveLength(2);
});

test('the hosting platform has no instance free for the first two requests: the result comes all the same', async ({ page }) => {
  await page.clock.install();
  const sent = checksSent(page);
  await answers(page, refused, refused, toTheMock);
  await check(page);
  await expect(checking(page)).toBeVisible();
  await clockUntil(page, () => expect(page.locator('#verdict-title')).toHaveText(VERDICT, { timeout: 100 }));
  expect(sent).toHaveLength(3);
});

for (const [name, answer, message] of [
  ['the hosting platform never has an instance free, which the page sees as no answer (20d)', refused, 'Can’t reach CrowdTrust. Your text is kept. Check your connection, then try again.'],
  ['a 503 without an Error object every time (20)', refusedInSight, BUSY],
] as const) {
  test(`${name}: four requests, then the text stays in the box`, async ({ page }) => {
    await page.clock.install();
    const sent = checksSent(page);
    await answers(page, answer);
    await check(page);
    await clockUntil(page, () => expect(alert(page)).toBeVisible({ timeout: 100 }));
    await expect(alert(page)).toHaveText(message);
    await expect(box(page)).toHaveValue(texts.buses);
    await page.clock.runFor(60_000);
    expect(sent).toHaveLength(4);
  });
}

test('a check that stays running shows busy (20) after 30 s with the text kept, and Check asks again', async ({ page }) => {
  await page.clock.install();
  const sent = checksSent(page);
  const running = { check_id: 'chk_test', post_id: ids.pasted, status: 'running', progress: { stage: 'scoring', typical_seconds: 10 } };
  let polls = 0;
  const now = () => page.evaluate(() => Date.now());
  await page.route('**/checks/chk_test', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    await route.fulfill({ status: 200, headers: CORS, json: running });
    polls++;
  });
  await answers(page, (route) => route.fulfill({ status: 202, headers: CORS, json: running }), toTheMock);
  await check(page);
  await expect(checking(page)).toBeVisible();
  const start = await now();
  await clockUntil(page, () => expect(page.locator('#checking-hint')).toHaveText('Taking longer than usual', { timeout: 100 }));
  await expect(alert(page)).toHaveCount(0);
  await clockUntil(page, () => expect(alert(page)).toBeVisible({ timeout: 100 }));
  await expect(alert(page)).toHaveText(BUSY);
  await expect(box(page)).toHaveValue(texts.buses);
  // The page's own clock; the first running answer may have come a moment before it was read.
  expect((await now()) - start).toBeGreaterThan(29_000);
  expect(polls).toBeGreaterThan(0);
  expect(polls).toBeLessThanOrEqual(30);
  const asked = polls;
  await page.clock.runFor(60_000);
  expect([sent.length, polls]).toEqual([1, asked]);
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.locator('#verdict-title')).toHaveText(VERDICT);
  expect(sent).toHaveLength(2);
});

test('while it checks, Enter sends no second check: the box is out of reach', async ({ page }) => {
  const sent = checksSent(page);
  await answers(page, () => new Promise(() => {}));
  await check(page);
  await expect(checking(page)).toBeVisible();
  await page.keyboard.press('Enter');
  await page.evaluate(() => {
    const kept = document.querySelector<HTMLTextAreaElement>('.ct-hero__kept #paste')!;
    kept.focus();
    kept.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
  });
  expect(await page.evaluate(() => document.activeElement?.id)).not.toBe('paste');
  await expect(checking(page)).toBeVisible();
  expect(sent).toHaveLength(1);
});

test('the account page asks a busy service for the account again, and the sentence of Your vote weight comes (26)', async ({ page }) => {
  await page.goto('/');
  await page.evaluate((reader) => sessionStorage.setItem('ct:fake-user', JSON.stringify(reader)), { uid: 'sample-email', email: 'sample.reader@example.com', emailVerified: true, provider: 'password' });
  await page.clock.install();
  let asked = 0;
  await page.route('**/me', (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return asked++ ? route.fulfill({ headers: CORS, json: user() }) : busy(1)(route);
  });
  await page.goto('/account.html');
  await clockUntil(page, () => expect(page.locator('.ct-weight__text')).toBeVisible({ timeout: 100 }));
  expect(asked).toBe(2);
});

test('repeated taps on Real while the vote is out send one vote (4.3.2)', async ({ page }) => {
  await page.goto('/');
  await page.evaluate((reader) => sessionStorage.setItem('ct:fake-user', JSON.stringify(reader)), { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' });
  // The answers are the test's, not the mock's, which other tests vote at.
  const id = encodeURIComponent(ids.b);
  await page.route(`**/posts/${id}`, (route) => (route.request().method() === 'GET' ? route.fulfill({ headers: CORS, json: b13(true) }) : route.fallback()));
  await page.route('**/me', (route) => (route.request().method() === 'GET' ? route.fulfill({ headers: CORS, json: user() }) : route.fallback()));
  let answer!: () => void;
  const released = new Promise<void>((r) => (answer = r));
  const votes: unknown[] = [];
  await page.route(`**/posts/${id}/vote`, async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    votes.push(route.request().postDataJSON());
    await released;
    await route.fulfill({ headers: CORS, json: { ...b13Voted(), post_id: ids.b, vote: 'real' } });
  });
  await page.goto(`/result.html?post=${id}`);
  const real = page.getByRole('button', { name: 'Real' });
  await real.click();
  await real.click();
  await page.getByRole('button', { name: 'Fake' }).click();
  await expect.poll(() => votes.length).toBe(1);
  await real.click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  answer();
  await expect(page.getByText('You voted Real.')).toBeVisible();
  expect(votes).toEqual([{ vote: 'real' }]);
});
