import { chromium, test as base, type BrowserContext, type Page, type Worker } from '@playwright/test';
import { fileURLToPath } from 'node:url';

const dist = fileURLToPath(new URL('../dist', import.meta.url));
export const uiDir = fileURLToPath(new URL('../../shared/ui', import.meta.url));
export const POST_URL = 'https://x.com/sample_city_news/status/1845000000000000000';

// Shape of X's post markup, sample data only.
const xPage = `<!doctype html><html lang="en"><body><main>
  <article data-testid="tweet">
    <a href="/sample_city_news"><span>@sample_city_news</span></a>
    <a href="/sample_city_news/status/1845000000000000000"><time datetime="2026-10-12T08:30:00.000Z">Oct 12</time></a>
    <div data-testid="tweetText" lang="en">From next month all city buses will be free on weekends, the council confirmed today.</div>
  </article></main></body></html>`;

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
    // CT_BROWSER_CHANNEL=chrome CT_HEADED=1 npm run test:e2e (a branded browser loads extensions only when headed).
    const context = await chromium.launchPersistentContext('', {
      channel: process.env.CT_BROWSER_CHANNEL ?? 'chromium',
      headless: !process.env.CT_HEADED,
      reducedMotion: 'reduce',
      timezoneId: 'Asia/Kuala_Lumpur',
      args: [`--disable-extensions-except=${dist}`, `--load-extension=${dist}`],
    });
    await context.route('https://x.com/**', (route) => route.fulfill({ contentType: 'text/html', body: xPage }));
    await fetch('http://localhost:4010/__mock/scenario?name=normal');
    await use(context);
    await context.close();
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
