// The list "On this page" beside 23 and 30 at the wide layout: its one current item follows the section being read,
// after a scroll, a click on any item, a page opened with a fragment, and back.
import { expect, test, type Page } from '@playwright/test';
import { ready } from './helpers';

const PAGES = [
  ['23 how it works', '/how-it-works.html'],
  ['30 privacy', '/privacy.html'],
] as const;

const toc = (page: Page) => page.getByRole('navigation', { name: 'On this page' });

/** The items marked current, by their text: those whose li has is-current, and those whose link has aria-current. */
async function current(page: Page) {
  return toc(page).evaluate((nav) => ({
    items: Array.from(nav.querySelectorAll('li.is-current'), (li) => li.textContent),
    links: Array.from(nav.querySelectorAll('a[aria-current="location"]'), (a) => a.textContent),
  }));
}

async function expectCurrent(page: Page, name: string) {
  await expect.poll(() => current(page)).toEqual({ items: [name], links: [name] });
}

const names = (page: Page) => toc(page).locator('a').allTextContents();
const hrefs = (page: Page) => toc(page).locator('a').evaluateAll((as) => as.map((a) => a.getAttribute('href')!));

for (const height of [600, 1400]) {
  for (const [name, path] of PAGES) {
    test.describe(`${name}, 1280 by ${height} px`, () => {
      test.use({ viewport: { width: 1280, height } });

      test('wheeled from the top to the end in small steps, every item is current in turn, none skipped', async ({ page }) => {
        test.setTimeout(180_000);
        await page.goto(path);
        await ready(page);
        await page.evaluate(() => document.fonts.ready);
        const count = (await names(page)).length;
        expect(await page.evaluate(() => document.documentElement.scrollHeight - innerHeight)).toBeGreaterThan(0);
        await page.mouse.move(900, height / 2);
        const seen: number[] = [];
        const at: string[] = [];
        for (let step = 0; ; step++) {
          // Two frames after the move, so the page's scroll handler has run.
          const state = await page.evaluate(async () => {
            await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
            const lis = Array.from(document.querySelectorAll('.ct-toc li'));
            return {
              y: scrollY,
              end: Math.ceil(scrollY + innerHeight) >= document.documentElement.scrollHeight,
              items: lis.flatMap((li, i) => (li.classList.contains('is-current') ? [i] : [])),
              links: lis.flatMap((li, i) => (li.querySelector('a')?.getAttribute('aria-current') === 'location' ? [i] : [])),
            };
          });
          // At every step one item is current, and its link alone has aria-current.
          expect(state.items, `at ${state.y} px`).toHaveLength(1);
          expect(state.links, `at ${state.y} px`).toEqual(state.items);
          if (seen.at(-1) !== state.items[0]) {
            seen.push(state.items[0]!);
            at.push(`${state.items[0]} at ${state.y} px`);
          }
          if (state.end) break;
          expect(step, 'the page reaches its end').toBeLessThan(400);
          await page.mouse.wheel(0, 20);
          await page.waitForFunction((y) => scrollY !== y, state.y);
        }
        test.info().annotations.push({ type: 'current items, by scroll position', description: at.join(', ') });
        expect(seen).toEqual(Array.from({ length: count }, (_, i) => i));
      });

      test('a click on each item makes it current, the last one included, and back returns to the one before', async ({ page }) => {
        await page.goto(path);
        await ready(page);
        const all = await names(page);
        const ids = await hrefs(page);
        for (const [i, item] of all.entries()) {
          await toc(page).getByRole('link', { name: item, exact: true }).click();
          await expect(page).toHaveURL(new RegExp(`${ids[i]}$`));
          await expectCurrent(page, item);
        }
        // Back, from the last to the one before it, and from the first to the page as opened.
        await page.goBack();
        await expect(page).toHaveURL(new RegExp(`${ids.at(-2)}$`));
        await expectCurrent(page, all.at(-2)!);
        for (let i = all.length - 2; i > 0; i--) await page.goBack();
        await expect(page).toHaveURL(new RegExp(`${ids[0]}$`));
        await page.goBack();
        await expect(page).toHaveURL(new RegExp(`${path}$`));
        await expectCurrent(page, all[0]!);
        await page.goForward();
        await expectCurrent(page, all[0]!);
      });

      test('a page opened with each fragment shows its item current', async ({ page }) => {
        await page.goto(path);
        const all = await names(page);
        const ids = await hrefs(page);
        for (const [i, id] of ids.entries()) {
          // A fresh load each time: from the same page, a new fragment would only move it.
          await page.goto('about:blank');
          await page.goto(`${path}${id}`);
          await ready(page);
          await expectCurrent(page, all[i]!);
        }
      });
    });
  }
}

test('at the narrow layout the list is hidden and the page raises no error', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.setViewportSize({ width: 390, height: 800 });
  for (const [, path] of PAGES) {
    await page.goto(`${path}#${path === '/privacy.html' ? 'long' : 'data'}`);
    await ready(page);
    await expect(toc(page)).toBeHidden();
    await page.mouse.wheel(0, 2000);
    await page.evaluate(() => new Promise(requestAnimationFrame));
  }
  expect(errors).toEqual([]);
});
