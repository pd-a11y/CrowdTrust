import { expect, test, type Page } from '@playwright/test';
import { texts } from '../../shared/mock/fixtures';
import { axe, home, matchesReference, overflowX, screenUrl, settled, tabOrder } from './helpers';

const WIDTHS = [1280, 390] as const;

/** The final report's Figure A-7 has these two sentences, and the export of 23 does not yet. */
const withFigureA7 = (ref: Page) =>
  ref.evaluate(() => {
    const calibration = document.querySelector('#number + p')!;
    calibration.textContent = calibration.textContent!.replace('About half of posts scored near 50 turned out true.', 'In our test data, about half of posts scored near 50 were true.');
    const hash = document.querySelector('#record + p + .ct-callout li:last-child')!;
    hash.textContent = hash.textContent!.replace('a fingerprint of the whole score history', 'a fingerprint of the day’s score changes');
  });

/** The final report's Figure A-10 has these two paragraphs on the record on Ethereum, and the export of 30 does not yet. */
const withFigureA10 = (ref: Page) =>
  ref.evaluate(() => {
    const record = document.querySelector('#chain + p')!;
    record.textContent = record.textContent!.replace('under a keyed hash of the post’s ID', 'under a random code for the post');
    const link = document.querySelector('#chain + p + p')!;
    link.textContent = link.textContent!.replace(
      'When the project ends, the key that links the hashes to posts is deleted,',
      'Only our database links that code to the post. When the project ends, the database and its backups are deleted,',
    );
  });

async function pasteBuses(page: Page) {
  await home(page);
  await page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' }).fill(texts.buses);
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
}

for (const width of WIDTHS) {
  test.describe(`${width} px`, () => {
    test.use({ viewport: { width, height: 900 } });

    // With reduced motion, as the config has it, the example doesn't play: it is the result, as drawn.
    test('21 home looks like its screen', async ({ page }, info) => {
      await page.goto('/');
      await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
      await matchesReference(page, '/', 'web/21-home.html', `21-home-${width}`, info);
    });

    test('22 result looks like its screen', async ({ page }, info) => {
      await pasteBuses(page);
      const url = page.url();
      await matchesReference(page, url, 'web/22-result.html', `22-result-${width}`, info);
    });

    test('23 how it works looks like its screen', async ({ page }, info) => {
      await matchesReference(page, '/how-it-works.html', 'web/23-how-it-works.html', `23-how-it-works-${width}`, info, true, withFigureA7);
    });

    test('30 privacy looks like its screen', async ({ page }, info) => {
      await matchesReference(page, '/privacy.html', 'web/30-privacy.html', `30-privacy-${width}`, info, true, withFigureA10);
    });
  });
}

for (const [name, path] of [['21-home', '/'], ['23-how-it-works', '/how-it-works.html'], ['30-privacy', '/privacy.html']] as const) {
  test(`${name} passes axe, keeps the focus order and fits at 360 px`, async ({ page }, info) => {
    await page.setViewportSize({ width: 360, height: 800 });
    await page.goto(path);
    await settled(page);
    expect(await overflowX(page)).toBe(0);
    expect(await axe(page, info)).toEqual([]);
    await page.goto(screenUrl(`web/${name}.html`));
    const expected = await tabOrder(page);
    await page.goto(path);
    await settled(page);
    expect(await tabOrder(page)).toEqual(expected);
  });
}

// No screen of the package draws it: it is built as 30 is.
test('the page on getting the extension passes axe, fits at 360 px and offers the zip', async ({ page }, info) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto('/');
  await page.getByRole('link', { name: 'Get the Chrome extension' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Get the Chrome extension' })).toBeVisible();
  await settled(page);
  expect(await overflowX(page)).toBe(0);
  expect(await axe(page, info)).toEqual([]);
  await expect(page.getByRole('link', { name: 'Download the extension' })).toHaveAttribute('href', 'crowdtrust-extension.zip');
  await page.setViewportSize({ width: 1280, height: 800 });
  expect(await overflowX(page)).toBe(0);
  expect(await axe(page, info)).toEqual([]);
});

test('22 result passes axe, keeps the focus order and fits at 360 px', async ({ page }, info) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await pasteBuses(page);
  expect(await overflowX(page)).toBe(0);
  expect(await axe(page, info)).toEqual([]);
  const order = await tabOrder(page);
  await page.goto(screenUrl(`web/22-result.html`));
  expect(order).toEqual(await tabOrder(page));
});

test('a link that can’t be read asks for the text (FR-CL-5)', async ({ page }) => {
  await home(page);
  await page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' }).fill('https://x.com/sample_city_news/status/1845123456789012345');
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.getByRole('alert')).toHaveText('Couldn’t read this post. It may have been deleted. Paste the text instead.');
});

// Pass 7.8: a page fills its window, so its header, its one main and its footer are children of body.
for (const path of ['/', '/result.html?post=x%3A1845000000000000000', '/how-it-works.html', '/privacy.html', '/extension.html', '/new-password.html?mode=resetPassword&oobCode=sample-reset-code']) {
  test(`${path} is a header, one main and a footer, each a child of body`, async ({ page }) => {
    await page.goto(path);
    await expect(page.locator('body > main')).toHaveCount(1);
    await expect(page.locator('body > main .ct-article, body > main .ct-hero, body > main .ct-result-layout').first()).toBeVisible();
    expect(await page.evaluate(() => Array.from(document.body.children, (c) => c.tagName.toLowerCase()))).toEqual(['header', 'main', 'footer']);
    expect(await page.locator('main').count()).toBe(1);
  });
}

test('voting on the website signs in first (FR-VT-1, FR-CL-4)', async ({ page }) => {
  await pasteBuses(page);
  const votes: (string | null)[] = [];
  page.on('request', (r) => r.url().endsWith('/vote') && votes.push(r.headers().authorization ?? null));
  await page.getByRole('button', { name: 'Real' }).click();
  await page.getByRole('button', { name: 'Continue with Google' }).click();
  await page.getByRole('button', { name: 'Agree and continue' }).click();
  await expect(page.locator('.ct-act')).toContainText('You voted Real.');
  expect(votes).toEqual(['Bearer mock-token-sample-google']);
  await expect(page.getByRole('link', { name: 'Account' })).toBeVisible();
  await page.getByRole('link', { name: 'Account' }).click();
  await expect(page.locator('.ct-account__email')).toHaveText('sample.reader@example.com');
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('link', { name: 'Sign in' })).toBeVisible();
});

test('an account that has not agreed to the privacy notice sees it before its vote, and the vote counts after Agree (14b)', async ({ page }) => {
  // The mock's no_consent scenario, played by page.route for this page alone, so no other test's account changes.
  let agreed = false;
  const fulfil = (status: number, body: unknown) => ({ status, headers: { 'Access-Control-Allow-Origin': '*' }, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route('**/me', async (route) => {
    if (route.request().method() !== 'GET' || agreed) return route.continue();
    const me = await (await route.fetch()).json();
    return route.fulfill(fulfil(200, { ...me, privacy_notice_version: null }));
  });
  await page.route('**/me/consent', (route) => {
    if (route.request().method() === 'POST') agreed = true;
    return route.continue();
  });
  await page.route('**/vote', (route) =>
    route.request().method() !== 'POST' || agreed ? route.continue() : route.fulfill(fulfil(403, { code: 'consent_required', message: 'Agree first.', reason: null, retry_after: null })),
  );
  await home(page);
  await page.evaluate(() =>
    sessionStorage.setItem('ct:fake-user', JSON.stringify({ uid: 'sample-email', email: 'sample.reader@example.com', emailVerified: true, provider: 'password' })),
  );
  await home(page);
  await page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' }).fill(`${texts.buses} The council agreed.`);
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  const sent: string[] = [];
  page.on('request', (r) => r.method() === 'POST' && /\/(vote|me\/consent)$/.test(r.url()) && sent.push(new URL(r.url()).pathname.split('/').at(-1)!));
  await page.getByRole('button', { name: 'Real' }).click();
  await expect(page.getByRole('dialog', { name: 'Before you sign up' })).toBeVisible();
  expect(sent).toEqual([]);
  await page.getByRole('button', { name: 'Agree and continue' }).click();
  await expect(page.locator('.ct-act')).toContainText('You voted Real.');
  expect(sent).toEqual(['consent', 'vote']);
  expect(await page.evaluate(() => localStorage.getItem('ct:privacy-agreed'))).toBe('1');
});
