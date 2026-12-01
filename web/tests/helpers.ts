import AxeBuilder from '@axe-core/playwright';
import { expect, type Page, type TestInfo } from '@playwright/test';
import { writeFileSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

export const uiDir = resolve(import.meta.dirname, '../../shared/ui');
/** A package screen as a file URL; works with Windows paths too. */
export const screenUrl = (path: string) => pathToFileURL(`${uiDir}/screens/${path}`).href;

export const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

/** The page's script has started (startSite): its header, its box and its dialogs answer from now on. */
export const ready = (page: Page) => page.waitForFunction(() => document.documentElement.dataset.ready === 'true');

/** The home, ready to be typed in. */
export async function home(page: Page) {
  await page.goto('/');
  await ready(page);
}

/** The page's clock, installed before, runs until `done` holds: the waits between the client's retries pass at once. */
export const clockUntil = (page: Page, done: () => Promise<unknown>) =>
  expect(async () => {
    await page.clock.runFor(1000);
    await done();
  }).toPass({ timeout: 25_000, intervals: [50] });

/** Every POST /checks the page sends from now on; a CORS preflight is not one. */
export function checksSent(page: Page) {
  const sent: string[] = [];
  page.on('request', (r) => r.method() === 'POST' && r.url().endsWith('/checks') && sent.push(r.postData() ?? ''));
  return sent;
}

export async function settled(page: Page) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(100);
}

/**
 * Screenshots the package screen, then compares the app with it. With `app` null, the page as it stands is the build;
 * the reference opens in a second tab. `fix` applies a documented difference to the reference before it is drawn, as
 * shared/src/test/parity.ts does to the markup.
 */
export async function matchesReference(page: Page, app: string | null, reference: string, name: string, info: TestInfo, fullPage = true, fix?: (ref: Page) => Promise<unknown>) {
  const refPage = app === null ? await page.context().newPage() : page;
  if (app === null) await refPage.setViewportSize(page.viewportSize()!);
  await refPage.goto(pathToFileURL(`${uiDir}/screens/${reference}`).href);
  if (fix) await fix(refPage);
  await settled(refPage);
  const ref = await refPage.screenshot({ fullPage });
  if (app === null) await refPage.close();
  const path = info.snapshotPath(`${name}.png`);
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, ref);
  await info.attach(`${name}-reference.png`, { body: ref, contentType: 'image/png' });
  if (app !== null) await page.goto(app);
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
