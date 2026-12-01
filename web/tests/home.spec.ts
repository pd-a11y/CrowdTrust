// The home (21 to 21c): the check runs here, its messages stand under the box, and a result opens the result page,
// which is handed the result. The mock's links play the unreadable posts; page.route plays the service's answers, so
// no test changes the mock's scenario under another.
import { expect, test, type Page, type Route } from '@playwright/test';
import { pasted13, texts, urls } from '../../shared/mock/fixtures';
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

// A check takes seconds, and the header stays: a dialog opened meanwhile (27 to 27g) is not taken away by the check's answer.
test.describe('a dialog opened while a check runs', () => {
  /** The check's answer, the mock's own unless `status` is given, waits for `answer()`. */
  async function running(page: Page, status?: number) {
    let answer!: () => void;
    const answered = new Promise<void>((r) => (answer = r));
    await serve(page, async (route) => {
      await answered;
      if (status === undefined) return route.continue();
      return route.fulfill({ status, headers: { 'Access-Control-Allow-Origin': '*' }, json: error('service_unavailable', { retry_after: 30 }) });
    });
    const ended = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith('/checks'));
    await check(page, texts.buses);
    await expect(page.getByRole('heading', { name: 'Checking this post…' })).toBeVisible();
    return async () => {
      answer();
      await ended;
      // The page has had the answer for a moment: what it would draw, it has drawn.
      await page.waitForTimeout(500);
    };
  }

  /** 27b with an email and part of a password typed, the focus in the password. */
  async function typing(page: Page) {
    await page.getByRole('link', { name: 'Sign in' }).click();
    await page.getByRole('button', { name: 'Use email' }).click();
    const dialog = page.getByRole('dialog', { name: 'Sign in' });
    await dialog.locator('#email').fill('sample.reader@example.com');
    await dialog.locator('#password').pressSequentially('sample');
    return dialog;
  }

  test('stays, with what is typed in it, when the result comes; closed, the result page opens', async ({ page }) => {
    const answer = await running(page);
    const dialog = await typing(page);
    await answer();
    await expect(page).toHaveURL(/\/$/);
    await expect(dialog.locator('#email')).toHaveValue('sample.reader@example.com');
    await expect(dialog.locator('#password')).toBeFocused();
    await page.keyboard.type('password');
    await expect(dialog.locator('#password')).toHaveValue('samplepassword');
    await page.keyboard.press('Escape');
    await expect(page).toHaveURL(/\/result\.html\?post=text%3A/);
    await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  });

  test('signed in there, the result page opens, signed in', async ({ page }) => {
    const answer = await running(page);
    const dialog = await typing(page);
    await answer();
    await page.keyboard.type('password');
    await dialog.getByRole('button', { name: 'Sign in' }).click();
    await expect(page).toHaveURL(/\/result\.html\?post=text%3A/);
    await expect(page.getByRole('link', { name: 'Account' })).toBeVisible();
  });

  test('a message waits too: closed, it stands under the box', async ({ page }) => {
    const answer = await running(page, 503);
    const dialog = await typing(page);
    await answer();
    await expect(page.locator('.ct-alert')).toHaveCount(0);
    await expect(dialog.locator('#password')).toHaveValue('sample');
    await page.keyboard.press('Escape');
    await expect(page.getByRole('alert')).toHaveText('CrowdTrust is busy right now. Your text is kept. Try again in a moment.');
    await expect(box(page)).toHaveValue(texts.buses);
  });
});

// The result page reads the post of a shared link, or of a row of Your votes. When that can't be read now, the page keeps
// its address, says why and offers Try again. A post that was never checked gives 22b.
test.describe('a result link that can’t be read', () => {
  const LINK = '/result.html?post=x%3A1845000000000000000';
  const read = (page: Page, handle: (route: Route) => unknown) =>
    page.route((url) => url.origin === 'http://localhost:4010' && /^\/posts\/[^/]+$/.test(url.pathname), (route) => (route.request().method() === 'GET' ? handle(route) : route.fallback()));
  const refuse = (status: number, body: unknown) => (route: Route) => route.fulfill({ status, headers: { 'Access-Control-Allow-Origin': '*' }, json: body });
  const busy = refuse(503, error('service_unavailable', { retry_after: 30 }));

  for (const [name, handle, title, body] of [
    ['busy (20)', busy, 'CrowdTrust is busy right now.', 'Try again in a moment.'],
    ['too many requests (20b)', refuse(429, error('rate_limited', { retry_after: 60 })), 'Too many checks in a short time.', 'Try again in a minute.'],
    ['no connection (20d)', (route: Route) => route.abort('connectionrefused'), 'Can’t reach CrowdTrust.', 'Check your connection, then try again.'],
  ] as const) {
    test(`${name}: the page says so and keeps its address`, async ({ page }, info) => {
      await page.setViewportSize({ width: 360, height: 800 });
      await page.clock.install();
      await read(page, handle);
      await page.goto(LINK);
      await clockUntil(page, () => expect(page.getByRole('heading', { level: 1, name: title })).toBeVisible({ timeout: 100 }));
      await expect(page.locator('main .ct-article__lead')).toHaveText(body);
      await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible();
      await expect(page).toHaveURL(/\/result\.html\?post=x%3A1845000000000000000$/);
      expect(await overflowX(page)).toBe(0);
      expect(await axe(page, info)).toEqual([]);
    });
  }

  test('Try again reads it again, also a pasted text’s', async ({ page }) => {
    let reads = 0;
    await read(page, (route) => (reads++ ? route.fulfill({ headers: { 'Access-Control-Allow-Origin': '*' }, json: pasted13() }) : busy(route)));
    await page.goto(`/result.html?post=text%3A${'0'.repeat(64)}`);
    await page.getByRole('button', { name: 'Try again' }).click();
    await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  });

  /** The read is held until `answer()`; Sign in is open, with an email typed in it. */
  async function signingIn(page: Page, handle: (route: Route) => unknown) {
    let answer!: () => void;
    const answered = new Promise<void>((r) => (answer = r));
    await read(page, async (route) => {
      await answered;
      await handle(route);
    });
    const ended = page.waitForResponse((r) => r.request().method() === 'GET' && r.url().endsWith('/posts/x%3A1845000000000000000'));
    await page.goto(LINK);
    await ready(page);
    await page.getByRole('link', { name: 'Sign in' }).click();
    await page.getByRole('button', { name: 'Use email' }).click();
    await page.locator('#email').fill('sample.reader@example.com');
    answer();
    await ended;
    await page.waitForTimeout(500);
    await expect(page.locator('#email')).toHaveValue('sample.reader@example.com');
    await page.keyboard.press('Escape');
  }

  test('read while Sign in is open: the dialog stays, with what is typed in it', async ({ page }) => {
    await signingIn(page, busy);
    await expect(page.getByRole('heading', { level: 1, name: 'CrowdTrust is busy right now.' })).toBeVisible();
  });

  test('one this version can’t draw (20e), read while Sign in is open: the dialog stays, and closed, the home says why', async ({ page }) => {
    const odd = { ...pasted13(), score: { ...pasted13().score!, band: 'mostly_true' } };
    await signingIn(page, (route) => route.fulfill({ headers: { 'Access-Control-Allow-Origin': '*' }, json: odd }));
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole('alert')).toContainText('This version can’t show the answer.');
  });

  for (const [name, status, code] of [
    ['never checked', 404, 'not_found'],
    ['an address that is no post’s', 400, 'invalid_request'],
  ] as const) {
    test(`${name}: Not checked yet (22b)`, async ({ page }) => {
      await read(page, refuse(status, error(code)));
      await page.goto(LINK);
      await expect(page.getByRole('heading', { name: 'Not checked yet' })).toBeVisible();
      await expect(page).toHaveURL(/\/result\.html/);
    });
  }
});

test('Check anyway that fails while Sign in is open: the dialog stays, and closed, the home says why', async ({ page }) => {
  let answer!: () => void;
  const answered = new Promise<void>((r) => (answer = r));
  await check(page, urls.c);
  await expect(page.getByRole('heading', { name: 'No checkable claim' })).toBeVisible();
  await serve(page, async (route) => {
    await answered;
    await route.fulfill({ status: 503, headers: { 'Access-Control-Allow-Origin': '*' }, json: error('service_unavailable', { retry_after: 30 }) });
  });
  const ended = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith('/checks'));
  await page.getByRole('button', { name: 'Check anyway' }).click();
  await page.getByRole('link', { name: 'Sign in' }).click();
  await page.getByRole('button', { name: 'Use email' }).click();
  await page.locator('#email').fill('sample.reader@example.com');
  answer();
  await ended;
  await page.waitForTimeout(500);
  await expect(page.locator('#email')).toHaveValue('sample.reader@example.com');
  await page.keyboard.press('Escape');
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('alert')).toHaveText('CrowdTrust is busy right now. Your text is kept. Try again in a moment.');
  await expect(box(page)).toHaveValue(urls.c);
});

// The package draws the home 800 px tall and taller; in a wide window that is lower, the parts stand closer together
// (shared/src/styles/fixes.css). The example here is the tallest: a pasted text no one has voted on.
test.describe('a wide and short window', () => {
  /** 21 with that example, in a window of this size. */
  async function open(page: Page, width: number, height: number) {
    await page.setViewportSize({ width, height });
    await page.route('**/posts/*', (route) =>
      route.request().method() === 'GET' ? route.fulfill({ headers: { 'Access-Control-Allow-Origin': '*' }, json: pasted13() }) : route.fallback(),
    );
    await page.goto('/');
    await expect(page.locator('.ct-example .ct-verdict__calib')).toBeVisible();
    await settled(page);
  }
  const bottom = async (page: Page, selector: string) => {
    const at = (await page.locator(selector).boundingBox())!;
    return at.y + at.height;
  };

  for (const [width, height] of [
    [1536, 735],
    [720, 735],
  ] as const) {
    test(`at ${width} × ${height} px the whole example is in the window, with Try this example`, async ({ page }, info) => {
      await open(page, width, height);
      expect(await bottom(page, '.ct-example')).toBeLessThanOrEqual(height);
      await expect(page.getByRole('button', { name: 'Try this example' })).toBeInViewport({ ratio: 1 });
      expect(await overflowX(page)).toBe(0);
      expect(await axe(page, info)).toEqual([]);
      // Two lines of the box, and the two columns of the card start on one line.
      expect(await page.locator('#paste').evaluate((box) => box.clientHeight - 22)).toBeGreaterThanOrEqual(2 * 22);
      const middle = async (selector: string) => {
        const at = (await page.locator(selector).boundingBox())!;
        return at.y + at.height / 2;
      };
      expect(Math.abs((await middle('.ct-example .ct-post__handle')) - (await middle('.ct-example .ct-label')))).toBeLessThanOrEqual(2);
    });
  }

  test('while it checks, the card keeps its height, and Cancel (after 20 s) is inside it', async ({ page }) => {
    await page.clock.install();
    await open(page, 1536, 735);
    const before = await page.locator('.ct-hero__card').boundingBox();
    await hold(page);
    await box(page).fill(texts.buses);
    await page.getByRole('button', { name: 'Check' }).click();
    await page.clock.runFor(21_000);
    await expect(page.getByRole('button', { name: 'Cancel' })).toBeVisible();
    expect(await page.locator('.ct-hero__card').boundingBox()).toEqual(before);
    expect(await bottom(page, '#checking-cancel')).toBeLessThanOrEqual(before!.y + before!.height - 14);
    expect((await page.locator('#checking-title').boundingBox())!.y).toBeGreaterThanOrEqual(before!.y + 14);
  });

  test('from 800 px on, and in a narrow window, the home is as the package draws it', async ({ page }) => {
    const height = async () => (await page.locator('.ct-hero').boundingBox())!.height;
    await open(page, 1280, 800);
    const drawn = await height();
    await page.setViewportSize({ width: 1280, height: 799 });
    expect(await height()).toBeLessThan(drawn);
    await page.setViewportSize({ width: 719, height: 900 });
    const narrow = await height();
    await page.setViewportSize({ width: 719, height: 700 });
    expect(await height()).toBe(narrow);
  });
});
