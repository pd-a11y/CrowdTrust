import { expect, test } from '@playwright/test';
import { states } from '../../shared/src/test/states';
import { axe, matchesReference, overflowX, settled, tabOrder, uiDir } from './helpers';

test.use({ viewport: { width: 360, height: 700 } });

for (const name of Object.keys(states)) {
  test.describe(name, () => {
    const app = `/harness.html?state=${name}`;

    test('looks like its screen', async ({ page }, info) => {
      await matchesReference(page, app, `panel/${name}.html`, name, info);
    });

    test('passes axe', async ({ page }, info) => {
      await page.goto(app);
      await settled(page);
      expect(await axe(page, info)).toEqual([]);
    });

    test('has the screen’s focus order', async ({ page }) => {
      await page.goto(`file://${uiDir}/screens/panel/${name}.html`);
      const expected = await tabOrder(page);
      await page.goto(app);
      expect(await tabOrder(page)).toEqual(expected);
    });

    test('fits at 320 px', async ({ page }) => {
      await page.setViewportSize({ width: 320, height: 700 });
      await page.goto(app);
      await settled(page);
      expect(await overflowX(page)).toBe(0);
    });
  });
}
