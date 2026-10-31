import AxeBuilder from '@axe-core/playwright';
import { expect, type Page, type TestInfo } from '@playwright/test';
import { writeFileSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';

export const uiDir = resolve(import.meta.dirname, '../../shared/ui');
export const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

export async function settled(page: Page) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(100);
}

/** Screenshots the package screen, then compares the app with it. */
export async function matchesReference(page: Page, app: string, reference: string, name: string, info: TestInfo, fullPage = true) {
  await page.goto(`file://${uiDir}/screens/${reference}`);
  await settled(page);
  const ref = await page.screenshot({ fullPage });
  const path = info.snapshotPath(`${name}.png`);
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, ref);
  await info.attach(`${name}-reference.png`, { body: ref, contentType: 'image/png' });
  await page.goto(app);
  await settled(page);
  await info.attach(`${name}-build.png`, { body: await page.screenshot({ fullPage }), contentType: 'image/png' });
  await expect(page).toHaveScreenshot(`${name}.png`, { fullPage, maxDiffPixelRatio: 0.002 });
}

export async function axe(page: Page, info: TestInfo) {
  const result = await new AxeBuilder({ page }).withTags([...WCAG, 'best-practice']).analyze();
  await info.attach('axe.json', { body: JSON.stringify({ url: page.url(), violations: result.violations, passes: result.passes.length }, null, 2), contentType: 'application/json' });
  return result.violations.map((v) => `${v.id} (${v.nodes.length})`);
}

/** The order Tab moves through, until it wraps. */
export async function tabOrder(page: Page): Promise<string[]> {
  const order: string[] = [];
  for (let i = 0; i < 40; i++) {
    await page.keyboard.press('Tab');
    const here = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return null;
      return `${el.tagName.toLowerCase()}:${(el.getAttribute('aria-label') ?? el.textContent ?? '').trim().replace(/\s+/g, ' ').slice(0, 40)}`;
    });
    if (!here || (order.length && here === order[0])) break;
    order.push(here);
  }
  return order;
}

export const overflowX = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
