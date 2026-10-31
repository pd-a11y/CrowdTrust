import { expect, test } from '@playwright/test';
import { sheets } from '../../shared/src/test/states';
import { axe, matchesReference, settled } from './helpers';

test.use({ viewport: { width: 360, height: 700 } });

for (const name of Object.keys(sheets)) {
  test.describe(name, () => {
    const app = `/harness.html?state=${name}`;

    test('looks like its screen', async ({ page }, info) => {
      await matchesReference(page, app, `panel/${name}.html`, name, info, false);
    });

    test('passes axe', async ({ page }, info) => {
      await page.goto(app);
      await settled(page);
      expect(await axe(page, info)).toEqual([]);
    });

    test('keeps focus inside and closes on Escape', async ({ page }) => {
      await page.goto(app);
      const inside = await page.locator('dialog.ct-sheet').evaluate((d) => d.querySelectorAll('a, button, input').length);
      for (let i = 0; i < inside + 2; i++) {
        await page.keyboard.press('Tab');
        expect(await page.evaluate(() => !!document.activeElement?.closest('dialog.ct-sheet'))).toBe(true);
      }
      await page.keyboard.press('Escape');
      await expect(page.locator('dialog.ct-sheet')).not.toHaveAttribute('open');
    });
  });
}
