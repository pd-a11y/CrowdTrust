import AxeBuilder from '@axe-core/playwright';
import { chromium, test as base, type BrowserContext, type Locator, type Page, type TestInfo, type Worker } from '@playwright/test';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const dist = fileURLToPath(new URL('../dist', import.meta.url));
export const uiDir = fileURLToPath(new URL('../../shared/ui', import.meta.url));
export const POST_URL = 'https://x.com/sample_city_news/status/1845000000000000000';
/** The website of the test build (VITE_WEB_BASE_URL's default, shared/vite/vite-base.mjs), where the panel's links go. */
export const WEB = 'http://localhost:5173';

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'];

/** Shape of X's post markup, sample data only: one post on its own page. */
export const xPostPage = (handle: string, id: string, text: string) => `<!doctype html><html lang="en"><body><main>
  <article data-testid="tweet">
    <a href="/${handle}"><span>@${handle}</span></a>
    <a href="/${handle}/status/${id}"><time datetime="2026-10-12T08:30:00.000Z">Oct 12</time></a>
    <div data-testid="tweetText" lang="en">${text}</div>
  </article></main></body></html>`;

const xPage = xPostPage('sample_city_news', '1845000000000000000', 'From next month all city buses will be free on weekends, the council confirmed today.');

/** Picks what the mock plays (shared/README.md, `mock/`). */
export const scenario = (name: string) => fetch(`http://localhost:4010/__mock/scenario?name=${name}`);

/** How often the mock was asked each thing since it was reset, such as `POST /checks`. */
export const requests = async () => (await (await fetch('http://localhost:4010/__mock/requests')).json()) as Record<string, number>;
export const resetRequests = () => fetch('http://localhost:4010/__mock/requests', { method: 'DELETE' });

interface Fixtures {
  context: BrowserContext;
  worker: Worker;
  extensionId: string;
  xTab: Page;
  openPanel: (query?: string) => Promise<Page>;
}

export const test = base.extend<Fixtures>({
  context: async ({}, use) => {
    // Playwright's own Chromium, headless. Where that build can't start, the installed Chrome or Edge runs the tests in a window:
    // CT_BROWSER_CHANNEL=chrome (or msedge) CT_HEADED=1 npm run test:e2e (a branded browser loads extensions only when headed).
    const context = await chromium.launchPersistentContext('', {
      channel: process.env.CT_BROWSER_CHANNEL ?? 'chromium',
      headless: !process.env.CT_HEADED,
      reducedMotion: 'reduce',
      timezoneId: 'Asia/Kuala_Lumpur',
      // No scrollbars, as in a headless browser: in a window, a page taller than the panel is drawn 15 px narrower until a
      // screenshot of all of it is taken, so the screen and the panel would not be the same width.
      args: [`--disable-extensions-except=${dist}`, `--load-extension=${dist}`, '--hide-scrollbars'],
    });
    await context.route('https://x.com/**', (route) => route.fulfill({ contentType: 'text/html', body: xPage }));
    // The website, which the panel's links open in a new tab: a stand-in page, since these tests run without web/'s server.
    await context.route(`${WEB}/**`, (route) => route.fulfill({ contentType: 'text/html', body: '<!doctype html><html lang="en-GB"><title>CrowdTrust</title></html>' }));
    await scenario('normal');
    await use(context);
    await context.close();
    // A mock that outlives this run (reuseExistingServer) is left as the next run expects it.
    await scenario('normal');
  },
  worker: async ({ context }, use) => {
    await use(context.serviceWorkers()[0] ?? (await context.waitForEvent('serviceworker')));
  },
  extensionId: async ({ worker }, use) => {
    await use(new URL(worker.url()).host);
  },
  xTab: async ({ context }, use) => {
    const page = await context.newPage();
    await page.goto(POST_URL);
    await use(page);
  },
  openPanel: async ({ context, extensionId }, use) => {
    await use(async (query = '') => {
      const page = await context.newPage();
      await page.setViewportSize({ width: 360, height: 700 });
      await page.goto(`chrome-extension://${extensionId}/sidepanel.html${query}`);
      return page;
    });
  },
});

export const expect = test.expect;

export const tabIdOf = (worker: Worker, url: string) =>
  worker.evaluate(async (u) => (await chrome.tabs.query({ url: u }))[0]!.id!, url);

/** Screenshots the package's screen at 360 × 700, then compares the panel with it, as the website's tests do. */
export async function matches(panel: Page, screen: string, info: TestInfo) {
  const ref = await panel.context().newPage();
  await ref.setViewportSize({ width: 360, height: 700 });
  await ref.goto(pathToFileURL(`${uiDir}/screens/panel/${screen}.html`).href);
  await ref.evaluate(() => document.fonts.ready);
  const png = await ref.screenshot({ fullPage: true });
  await ref.close();
  const path = info.snapshotPath(`${screen}.png`);
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, png);
  await info.attach(`${screen}-reference.png`, { body: png, contentType: 'image/png' });
  await panel.evaluate(() => document.fonts.ready);
  await info.attach(`${screen}-extension.png`, { body: await panel.screenshot({ fullPage: true }), contentType: 'image/png' });
  await expect(panel).toHaveScreenshot(`${screen}.png`, { fullPage: true, maxDiffPixelRatio: 0.002 });
}

/** axe on the panel as it stands: WCAG 2.2 AA and best practice. */
export const violations = async (page: Page) => (await new AxeBuilder({ page }).withTags(WCAG).analyze()).violations;

/**
 * A link drawn with the package's new-tab mark, found by the name a screen reader gets: the label, then ", opens in a
 * new tab". That text sits in a `ct-sr` span, which is positioned, so the browser puts a space before the comma.
 */
export const newTabLink = (scope: Page | Locator, label: string) =>
  scope.getByRole('link', { name: new RegExp(`^${label}\\s*, opens in a new tab$`) });

/**
 * A link to the website or another site opens it in a tab of its own: the panel takes the click (it prevents the
 * default) and hands the link to openExternal, which is chrome.tabs.create, and stays where it is.
 */
export async function opensInNewTab(panel: Page, link: Locator, url: string) {
  await expect(link).toHaveAttribute('href', url);
  await expect(link).toHaveAttribute('target', '_blank');
  await panel.evaluate(() => document.addEventListener('click', (e) => Object.assign(window, { ctClick: e }), { capture: true, once: true }));
  const opened = panel.context().waitForEvent('page');
  await link.click();
  const tab = await opened;
  await tab.waitForURL(url);
  expect(await panel.evaluate(() => (window as unknown as { ctClick?: Event }).ctClick?.defaultPrevented)).toBe(true);
  expect(new URL(panel.url()).pathname).toBe('/sidepanel.html');
  // In a window, the new tab is in front: bring the panel back, so what follows acts on a page that is drawn.
  await tab.close();
  await panel.bringToFront();
}
