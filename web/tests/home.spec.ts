// The home (21 to 21c): the check runs here, its messages stand under the box, and a result opens the result page,
// which is handed the result. The mock's links play the unreadable posts; page.route plays the service's answers, so
// no test changes the mock's scenario under another.
import { expect, test, type Page, type Route } from '@playwright/test';
import { texts, urls } from '../../shared/mock/fixtures';
import { axe, checksSent, clockUntil, home, matchesReference, overflowX, ready, settled } from './helpers';

const box = (page: Page) => page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' });

async function check(page: Page, text: string) {
  await page.goto('/');
  await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
  await box(page).fill(text);
  await page.getByRole('button', { name: 'Check' }).click();
}

/** Every POST /checks goes to `handle`; a CORS preflight goes on to the mock, which allows the site's origin. */
const serve = (page: Page, handle: (route: Route) => unknown) => page.route('**/checks', (route) => (route.request().method() === 'OPTIONS' ? route.continue() : handle(route)));
/** The check's request never gets its answer, so the home stays on 21c. */
const hold = (page: Page) => serve(page, () => {});
/** The service answers every check with `status` and `body`. */
const answer = (page: Page, status: number, body: unknown) =>
  serve(page, (route) => route.fulfill({ status, headers: { 'Access-Control-Allow-Origin': '*' }, contentType: 'application/json', body: JSON.stringify(body) }));
const error = (code: string, extra: Record<string, unknown> = {}) => ({ code, message: `Test: ${code}.`, reason: null, retry_after: null, ...extra });

/** 21c about 1 s in, as drawn: the request is held, and the clock is fixed once the bar has drawn its first second. */
async function checking(page: Page) {
  const start = new Date('2026-10-13T10:00:00+08:00');
  await hold(page);
  await page.goto('/');
  await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
  await page.clock.setFixedTime(start);
  await box(page).fill(texts.buses);
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.getByRole('heading', { name: 'Checking this post…' })).toBeVisible();
  await page.clock.setFixedTime(new Date(start.getTime() + 1000));
  await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '10');
}

for (const width of [1280, 390]) {
  test(`21c home, checking, looks like its screen at ${width} px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await checking(page);
    await settled(page);
    await matchesReference(page, null, 'web/21c-home-checking.html', `21c-${width}`, info);
  });
}

test('21c passes axe, fits at 360 px, and the card keeps its height', async ({ page }, info) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto('/');
  await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
  const before = await page.locator('.ct-hero__card').boundingBox();
  const example = await page.locator('.ct-example').boundingBox();
  await checking(page);
  await settled(page);
  expect(await overflowX(page)).toBe(0);
  expect(await axe(page, info)).toEqual([]);
  expect((await page.locator('.ct-hero__card').boundingBox())?.height).toBe(before?.height);
  expect((await page.locator('.ct-example').boundingBox())?.y).toBe(example?.y);
  // The box, its note and Check are kept in the card, out of reach.
  await expect(page.locator('.ct-hero__kept')).toHaveAttribute('inert', '');
  await expect(box(page)).toHaveCount(0);
});

test('while it checks, the hints come at 3 and 20 s, and Cancel returns to the box with its text', async ({ page }) => {
  await page.clock.install();
  await hold(page);
  await check(page, texts.buses);
  const hint = page.locator('#checking-hint');
  await expect(hint).toHaveText('');
  await page.clock.runFor(3100);
  await expect(hint).toHaveText('Usually about 10 seconds');
  await expect(page.getByRole('button', { name: 'Cancel' })).toBeHidden();
  await page.clock.runFor(17000);
  await expect(hint).toHaveText('Taking longer than usual');
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(box(page)).toHaveValue(texts.buses);
  await expect(box(page)).toBeFocused();
  await expect(page.getByRole('alert')).toHaveCount(0);
  await expect(page.getByRole('progressbar')).toHaveCount(0);
});

test('a page the browser keeps in its cache, shown again while checking, comes back to the box with its text', async ({ page }) => {
  await hold(page);
  await check(page, texts.buses);
  await expect(page.getByRole('heading', { name: 'Checking this post…' })).toBeVisible();
  await page.evaluate(() => dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })));
  await expect(box(page)).toHaveValue(texts.buses);
  await expect(page.getByRole('progressbar')).toHaveCount(0);
});

test('a result opens the result page, which is handed it: the post is not read again until a reload', async ({ page }) => {
  const reads: string[] = [];
  page.on('request', (r) => r.method() === 'GET' && /\/posts\/text%3A[^/]+$/.test(r.url()) && reads.push(r.url()));
  await check(page, texts.buses);
  await expect(page).toHaveURL(/\/result\.html\?post=text%3A/);
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  expect(reads).toEqual([]);
  await page.reload();
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  expect(reads).toHaveLength(1);
});

test('a post with no checkable claim opens its page, where Check anyway checks it again (UC-02)', async ({ page }) => {
  await check(page, urls.c);
  await expect(page).toHaveURL(/\/result\.html\?post=x%3A1845000000000000002$/);
  await expect(page.getByRole('heading', { name: 'No checkable claim' })).toBeVisible();
  // The page was handed the result and ran no check of its own: Check anyway checks the post it shows, by its link.
  const sent = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/checks'));
  await page.getByRole('button', { name: 'Check anyway' }).click();
  expect((await sent).postDataJSON()).toEqual({ url: urls.c, override_gate: true });
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  await expect(page.locator('.ct-verdict__note')).toHaveText('Checked anyway. This post may not make a factual claim.');
});

test('Try this example opens the example’s result at once', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Try this example' }).click();
  await expect(page).toHaveURL(/\/result\.html\?post=x%3A1845000000000000000$/);
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 51 out of 100: Uncertain');
});

test('before the page’s script is ready, Enter and Check do nothing: the browser never sends the text in the address', async ({ page }) => {
  // The sign-in module is held, so site.ts can't finish and the home's script doesn't start.
  let release = () => {};
  const held = new Promise<void>((r) => (release = r));
  await page.route('**/auth/fake.ts*', async (route) => {
    await held;
    await route.continue();
  });
  await page.goto('/', { waitUntil: 'commit' });
  // js/ct.js has loaded, so Enter submits the form; the guard in site.ts comes with it.
  await page.waitForFunction(() => 'CT' in window);
  await box(page).fill(texts.buses);
  await box(page).press('Enter');
  await page.getByRole('button', { name: 'Check' }).click();
  await page.waitForTimeout(300);
  expect(new URL(page.url()).search).toBe('');
  expect(await page.evaluate(() => document.documentElement.dataset.ready)).toBeUndefined();
  release();
  await ready(page);
  await expect(box(page)).toHaveValue(texts.buses);
  expect(new URL(page.url()).search).toBe('');
});

test('Enter checks, and Shift+Enter starts a new line', async ({ page }) => {
  await home(page);
  await box(page).fill('From next month all city buses will be free on weekends,');
  await box(page).press('Shift+Enter');
  await page.keyboard.type('the council confirmed today.');
  await expect(box(page)).toHaveValue('From next month all city buses will be free on weekends,\nthe council confirmed today.');
  await expect(page).toHaveURL(/\/$/);
  const checks: string[] = [];
  page.on('request', (r) => r.method() === 'POST' && r.url().endsWith('/checks') && checks.push(r.postData() ?? ''));
  await box(page).press('Enter');
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  expect(checks).toHaveLength(1);
});

// The messages under the box (21b, and the README's notes for the website): the box keeps its text, editing clears them.
// A link that can't be used marks the box invalid, as 21b draws it; X not responding says nothing about the link, so the
// box stays as it is.
const unreadable = [
  ['a deleted post (04)', urls.unreadable, 'Couldn’t read this post. It may have been deleted. Paste the text instead.', true],
  ['X not responding (04b)', urls.unavailable, 'Couldn’t read this post. X didn’t respond. Check again in a moment.', false],
  ['a private post (04c)', urls.private, 'This post is private. CrowdTrust reads public posts only.', true],
  ['a short link (04d)', urls.shortLink, 'Can’t use this link. CrowdTrust reads links to posts on X. Paste the post’s own link, or its text.', true],
] as const;

for (const [name, link, message, invalid] of unreadable) {
  test(`${name}: the link stays in the box, with the message under it`, async ({ page }) => {
    await check(page, link);
    await expect(page.getByRole('alert')).toHaveText(message);
    await expect(box(page)).toHaveValue(link);
    if (invalid) await expect(box(page)).toHaveAttribute('aria-invalid', 'true');
    else await expect(box(page)).not.toHaveAttribute('aria-invalid', 'true');
    await expect(box(page)).toHaveAttribute('aria-describedby', invalid ? 'paste-error paste-note paste-keys' : 'paste-note paste-keys');
    await expect(box(page)).toBeFocused();
    await box(page).press('End');
    await page.keyboard.type('?');
    await expect(page.getByRole('alert')).toHaveCount(0);
    await expect(box(page)).toHaveAttribute('aria-describedby', 'paste-note paste-keys');
  });
}

// How often the check is sent: a wait of 30 or 60 s is the reader's, and no connection is tried three times more (B.4).
const failures = [
  ['busy (20)', (p: Page) => answer(p, 503, error('service_unavailable', { retry_after: 30 })), 'CrowdTrust is busy right now. Your text is kept. Try again in a moment.', 1],
  ['too many checks (20b)', (p: Page) => answer(p, 429, error('rate_limited', { retry_after: 60 })), 'Too many checks in a short time. Try again in a minute.', 1],
  ['a post that can’t be checked (20c)', (p: Page) => answer(p, 422, error('check_failed')), 'CrowdTrust can’t check this post. The service is working, so trying again won’t help. Change the text, or check another post.', 1],
  ['no connection (20d)', (p: Page) => serve(p, (route) => route.abort('connectionrefused')), 'Can’t reach CrowdTrust. Your text is kept. Check your connection, then try again.', 4],
  ['an answer this version doesn’t know (20e)', (p: Page) => answer(p, 200, { check_id: 'chk_test', post_id: 'text:test', status: 'queued' }), 'This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.', 1],
] as const;

for (const [name, serve, message, tries] of failures) {
  test(`${name}: the text stays in the box, with the message under it`, async ({ page }) => {
    const sent = checksSent(page);
    if (tries > 1) await page.clock.install();
    await serve(page);
    await check(page, texts.buses);
    if (tries > 1) await clockUntil(page, () => expect(page.getByRole('alert')).toBeVisible({ timeout: 100 }));
    await expect(page.getByRole('alert')).toHaveText(message);
    expect(sent).toHaveLength(tries);
    await expect(box(page)).toHaveValue(texts.buses);
    // About the service, not the box: the box isn't marked invalid.
    await expect(box(page)).not.toHaveAttribute('aria-invalid', 'true');
    await box(page).press('End');
    await page.keyboard.type('!');
    await expect(page.getByRole('alert')).toHaveCount(0);
  });
}

test('20c after a link ends at “won’t help.”', async ({ page }) => {
  await answer(page, 422, error('check_failed'));
  await check(page, urls.d);
  await expect(page.getByRole('alert')).toHaveText('CrowdTrust can’t check this post. The service is working, so trying again won’t help.');
});

test('22b: Check this post goes to the home and checks the post there', async ({ page }) => {
  await page.goto('/result.html?post=x%3A1845000000000000099');
  await page.getByRole('link', { name: 'Check this post' }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('alert')).toHaveText('Couldn’t read this post. It may have been deleted. Paste the text instead.');
  await expect(box(page)).toHaveValue('https://x.com/i/status/1845000000000000099');
  // A later moment: the example is at rest, its strip glides when it comes into view.
  await expect(page.locator('.ct-example__stack')).toHaveCount(0);
  await expect(page.locator('.ct-example .ct-strip')).toHaveAttribute('data-ct-glide', 'view');
});

test('under a message, during a check and under a dialog the example is at rest, as 21b, 21c and 27 draw it', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.ct-example__stack[data-ct-replay]')).toHaveCount(1);
  await page.getByRole('link', { name: 'Sign in' }).click();
  await expect(page.getByRole('dialog', { name: 'Sign in' })).toBeVisible();
  await expect(page.locator('.ct-example__stack')).toHaveCount(0);
  await expect(page.locator('.ct-example__result > .ct-verdict .ct-strip')).toHaveAttribute('data-ct-glide', 'view');
});
