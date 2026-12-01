import { expect, test, type Page } from '@playwright/test';
import { axe, matchesReference, overflowX, screenUrl, settled, tabOrder } from './helpers';

async function signIn(page: Page) {
  await page.goto('/');
  await page.evaluate(() =>
    sessionStorage.setItem('ct:fake-user', JSON.stringify({ uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' })),
  );
}

for (const width of [1280, 390]) {
  test(`24 needs votes looks like its screen at ${width} px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await signIn(page);
    await page.goto('/needs-votes.html');
    await expect(page.locator('.ct-needs__row')).toHaveCount(4);
    await matchesReference(page, '/needs-votes.html', 'web/24-needs-votes.html', `24-needs-votes-${width}`, info);
  });
}

test('24 passes axe, keeps the focus order and fits at 360 px', async ({ page }, info) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await signIn(page);
  await page.goto('/needs-votes.html');
  await expect(page.locator('.ct-needs__row')).toHaveCount(4);
  await settled(page);
  expect(await overflowX(page)).toBe(0);
  expect(await axe(page, info)).toEqual([]);
  const order = await tabOrder(page);
  await page.goto(screenUrl(`web/24-needs-votes.html`));
  expect(order).toEqual(await tabOrder(page));
});

test('a list that can’t be read says so, and is not an empty one', async ({ page }) => {
  await signIn(page);
  await page.route('**/needs-votes', (route) =>
    route.request().method() === 'GET' && route.request().resourceType() === 'fetch'
      ? route.fulfill({ status: 503, headers: { 'Access-Control-Allow-Origin': '*' }, json: { code: 'service_unavailable', message: 'Test.', reason: null, retry_after: 30 } })
      : route.fallback(),
  );
  await page.goto('/needs-votes.html');
  await expect(page.getByRole('alert')).toHaveText('CrowdTrust is busy right now. Try again in a moment.');
  await expect(page.locator('.ct-needs')).toHaveCount(0);
});

for (const path of ['/needs-votes.html', '/account.html']) {
  test(`signed out, ${path} goes home, and says nothing on the way`, async ({ page }) => {
    // The home comes late, so that there is time for an alert to be drawn before it.
    await page.route((url) => url.pathname === '/' && url.port === '5173', async (route) => {
      await new Promise((r) => setTimeout(r, 1500));
      await route.continue();
    });
    await page.addInitScript(() => {
      const seen = () => document.querySelector('[role="alert"]') && sessionStorage.setItem('test:alert', location.pathname);
      new MutationObserver(seen).observe(document, { childList: true, subtree: true });
    });
    await page.goto(path, { waitUntil: 'commit' });
    await expect(page).toHaveURL(/\/$/, { timeout: 10_000 });
    expect(await page.evaluate(() => sessionStorage.getItem('test:alert'))).toBeNull();
  });
}
