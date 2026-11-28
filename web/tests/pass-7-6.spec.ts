// Pass 7.6: the states the documents describe, the helpful question, Report a problem and the tooltips.
import { expect, test, type Page } from '@playwright/test';
import { texts } from '../../shared/mock/fixtures';
import { axe, home, matchesReference, overflowX, settled } from './helpers';

async function pasteBuses(page: Page) {
  await home(page);
  await page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' }).fill(texts.buses);
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
}

test('an empty box says what to paste, and editing clears the message (01b on the website)', async ({ page }) => {
  await home(page);
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.locator('#paste-error')).toHaveText('Nothing to check yet. Paste a link to a post, or the text itself.');
  await expect(page.locator('#paste')).toHaveAttribute('aria-invalid', 'true');
  await page.locator('#paste').fill('x');
  await expect(page.locator('#paste-error')).toHaveCount(0);
  await expect(page.locator('#paste')).not.toHaveAttribute('aria-invalid', 'true');
});

test('over 5,000 characters stays in the box with the message under it (01c on the website)', async ({ page }) => {
  await home(page);
  await page.locator('#paste').fill(texts.article);
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.locator('#paste-error')).toHaveText('Over 5,000 characters. Paste just the part that makes the claim.');
  await expect(page.locator('#paste')).toHaveValue(texts.article);
});

for (const width of [1280, 390]) {
  test(`a result link with no result offers a check (22b) at ${width} px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/result.html?post=x%3A1845000000000000099');
    await expect(page.getByRole('heading', { name: 'Not checked yet' })).toBeVisible();
    await settled(page);
    await matchesReference(page, null, 'web/22b-not-checked.html', `22b-not-checked-${width}`, info);
  });
}

test('22b passes axe, fits at 360 px, and Check this post checks the post on the home', async ({ page }, info) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto('/result.html?post=x%3A1845000000000000099');
  await expect(page.getByRole('heading', { name: 'Not checked yet' })).toBeVisible();
  await settled(page);
  expect(await overflowX(page)).toBe(0);
  expect(await axe(page, info)).toEqual([]);
  await page.getByRole('link', { name: 'Check this post' }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.locator('#paste-error')).toHaveText('Couldn’t read this post. It may have been deleted. Paste the text instead.');
});

test('a thumb under the explanation goes to the API and stays pressed on the next visit (FR-CL-7)', async ({ page }) => {
  await pasteBuses(page);
  const rated = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/helpful'));
  await page.getByRole('button', { name: 'Helpful', exact: true }).click();
  expect((await rated).postDataJSON()).toEqual({ helpful: true });
  await expect(page.getByRole('button', { name: 'Helpful', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', { name: 'Helpful', exact: true })).toBeFocused();
  await expect(page.locator('.ct-helpful [role="status"]')).toHaveText('Feedback sent.');
  await page.reload();
  await expect(page.locator('#verdict-title')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Helpful', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: 'Not helpful' }).click();
  await expect(page.getByRole('button', { name: 'Not helpful' })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', { name: 'Helpful', exact: true })).toHaveAttribute('aria-pressed', 'false');
});

test('Report a problem opens the sheet, and the report goes to the API (FR-CL-8)', async ({ page }) => {
  await pasteBuses(page);
  await page.getByRole('link', { name: 'Report a problem' }).click();
  const dialog = page.getByRole('dialog', { name: 'Report a problem' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('radio')).toHaveCount(2);
  await expect(dialog.getByRole('radio', { name: 'A link doesn’t work' })).toBeChecked();
  await dialog.getByRole('radio', { name: 'Something else' }).check();
  await dialog.locator('#report-details').fill('The date is wrong.');
  const sent = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/report'));
  await dialog.getByRole('button', { name: 'Send report' }).click();
  expect((await sent).postDataJSON()).toEqual({ problem: 'other', details: 'The date is wrong.' });
  await expect(page.getByRole('dialog', { name: 'Report sent' })).toBeVisible();
  await page.getByRole('button', { name: 'Done' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Report a problem' })).toBeFocused();
});

test('an icon button names itself on hover and on focus, and Escape hides the tip (WCAG 2.2, 1.4.13)', async ({ page }) => {
  await page.goto('/harness.html?state=09-mostly-machine');
  const button = page.getByRole('button', { name: 'Check another post' });
  const tip = button.locator('.ct-tip');
  await expect(tip).toBeHidden();
  await button.hover();
  await expect(tip).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(tip).toBeHidden();
  await page.mouse.move(0, 0);
  await page.keyboard.press('Tab');
  await expect(button).toBeFocused();
  await expect(tip).toBeVisible();
});

test('the Menu moves through its rows with the arrow keys, Home and End', async ({ page }) => {
  await page.goto('/harness.html?state=25-menu-signed-out');
  const menu = page.getByRole('dialog', { name: 'Menu' });
  await expect(menu).toBeVisible();
  await menu.getByRole('button', { name: 'Close' }).focus();
  await page.keyboard.press('ArrowDown');
  await expect(menu.getByRole('link', { name: 'Check another post' })).toBeFocused();
  await page.keyboard.press('End');
  await expect(menu.getByRole('link', { name: 'Report a problem' })).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(menu.getByRole('link', { name: 'Check another post' })).toBeFocused();
  await page.keyboard.press('ArrowUp');
  await expect(menu.getByRole('link', { name: 'Report a problem' })).toBeFocused();
  await page.keyboard.press('Home');
  await expect(menu.getByRole('link', { name: 'Check another post' })).toBeFocused();
});

test('Enter in the paste box checks, once (Pass 7.8: js/ct.js submits the form)', async ({ page }) => {
  await home(page);
  await page.locator('#paste').fill(texts.buses);
  const checks: string[] = [];
  page.on('request', (r) => r.method() === 'POST' && r.url().endsWith('/checks') && checks.push(r.url()));
  await page.locator('#paste').press('Enter');
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  expect(checks).toHaveLength(1);
});
