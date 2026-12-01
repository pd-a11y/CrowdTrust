// When the website's tooltips show (package README: to a pointer that rests on an icon button, and at once on keyboard
// focus): not on the focus the code moves after a tap or a click, which Safari calls visible, and never on a screen that
// nothing can rest on.
import { expect, test, type Page } from '@playwright/test';
import { ready } from './helpers';

/** The Sign in sheet, with the focus on its Close button, as it opens. */
const closeOf = (page: Page) => page.getByRole('dialog', { name: 'Sign in' }).getByRole('button', { name: 'Close' });
const focusVisible = (page: Page) => closeOf(page).evaluate((button) => button.matches(':focus-visible'));

test('with a pointer: a sheet that opens shows no tooltip on its Close button, the keyboard’s focus and a resting pointer do', async ({ page }) => {
  await page.goto('/');
  await ready(page);
  // Pressed by the code, with no key and no pointer before it: the focus the sheet then moves is visible, as in Safari.
  await page.getByRole('link', { name: 'Sign in' }).evaluate((link: HTMLElement) => link.click());
  const tip = closeOf(page).locator('.ct-tip');
  await expect(closeOf(page)).toBeFocused();
  expect(await focusVisible(page)).toBe(true);
  await expect(tip).toBeHidden();
  // The keyboard goes on from it and comes back.
  await page.keyboard.press('Tab');
  await page.keyboard.press('Shift+Tab');
  await expect(closeOf(page)).toBeFocused();
  await expect(tip).toBeVisible();
  // A press of the pointer anywhere ends that, the focus staying where it is.
  await page.evaluate(() => document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })));
  expect(await focusVisible(page)).toBe(true);
  await expect(tip).toBeHidden();
  await closeOf(page).hover();
  await expect(tip).toBeVisible();
});

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test('a sheet that a tap opens shows no tooltip on its Close button, nor does any focus', async ({ page }) => {
    await page.goto('/');
    await ready(page);
    expect(await page.evaluate(() => matchMedia('(hover: none)').matches)).toBe(true);
    await page.getByRole('link', { name: 'Sign in' }).tap();
    const tip = closeOf(page).locator('.ct-tip');
    await expect(closeOf(page)).toBeFocused();
    await expect(tip).toBeHidden();
    // As after a word typed on the phone's own keyboard: the focus is visible, and the key has been pressed.
    await page.keyboard.press('Tab');
    await page.keyboard.press('Shift+Tab');
    await expect(closeOf(page)).toBeFocused();
    expect(await focusVisible(page)).toBe(true);
    await expect(tip).toBeHidden();
  });
});
