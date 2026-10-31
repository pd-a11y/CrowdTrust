import { expect, test, type Page } from '@playwright/test';
import { axe, matchesReference, overflowX, settled, tabOrder, uiDir } from './helpers';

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
  await page.goto(`file://${uiDir}/screens/web/24-needs-votes.html`);
  expect(order).toEqual(await tabOrder(page));
});

test('signed out, Needs votes goes home', async ({ page }) => {
  await page.goto('/needs-votes.html');
  await expect(page).toHaveURL(/\/$/);
});
