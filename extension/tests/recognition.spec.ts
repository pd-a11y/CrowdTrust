// Recognition failures (table 4.10, appendix B.13): a Check with CrowdTrust that finds no post is counted, and the
// panel's next request reports the count with the extension's version (system design 4.1.3).
import type { Worker } from '@playwright/test';
import { texts } from '../../shared/mock/fixtures';
import { expect, POST_URL, tabIdOf, test } from './fixtures';

const KEY = 'recognitionFailures';
const PASTE = 'Paste a link to a post, or the text itself';

/** Check with CrowdTrust on the X tab, as the context menu calls it; `linkUrl` is the link that was right-clicked, if any. */
const menuClick = (worker: Worker, tabId: number, linkUrl?: string) =>
  worker.evaluate(
    async ([id, link]) => {
      const tab = await chrome.tabs.get(id);
      const { crowdtrust } = globalThis as unknown as { crowdtrust: { onMenuClick: (i: object, t: chrome.tabs.Tab) => Promise<void> } };
      await crowdtrust.onMenuClick({ menuItemId: 'check', ...(link ? { linkUrl: link } : {}) }, tab);
    },
    [tabId, linkUrl] as const,
  );

const stored = (worker: Worker) => worker.evaluate(async (key) => (await chrome.storage.local.get(key))[key] ?? 0, KEY);

test('only a check that finds no post counts as a failure (B.13)', async ({ worker, xTab }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  // Pointing at the post: the content script reads it.
  await xTab.locator('[data-testid="tweetText"]').dispatchEvent('contextmenu');
  await menuClick(worker, tabId);
  expect(await stored(worker)).toBe(0);
  // Pointing outside the post, on no link: the panel opens at the paste box.
  await xTab.locator('main').dispatchEvent('contextmenu');
  await menuClick(worker, tabId);
  expect(await stored(worker)).toBe(1);
  // Outside the post, but on a post's link: the link gives the post.
  await menuClick(worker, tabId, POST_URL);
  expect(await stored(worker)).toBe(1);
  // On a link that is not a post's: no post again.
  await menuClick(worker, tabId, 'https://x.com/sample_city_news');
  expect(await stored(worker)).toBe(2);
});

test('the panel’s next request reports the failure with the extension’s version, and the count goes back to zero (table 4.10)', async ({ worker, xTab, openPanel }) => {
  const panel = await openPanel();
  await expect(panel.locator('h1')).toHaveText('New check');
  const tabId = await tabIdOf(worker, xTab.url());
  await xTab.locator('main').dispatchEvent('contextmenu');
  await menuClick(worker, tabId);
  await expect(panel.locator('h1')).toHaveText('New check');
  expect(await stored(worker)).toBe(1);

  const toApi = (url: string) => url.startsWith('http://localhost:4010/');
  const sent: Record<string, string>[] = [];
  panel.on('request', (r) => {
    if (toApi(r.url())) void r.allHeaders().then((h) => sent.push(h));
  });
  const first = panel.waitForRequest((r) => toApi(r.url()));
  const box = panel.getByRole('textbox', { name: PASTE });
  await box.fill(texts.buses);
  await box.press('Enter');
  const headers = await (await first).allHeaders();
  const version = await worker.evaluate(() => chrome.runtime.getManifest().version);
  expect(headers['x-client-recognition-failures']).toBe('1');
  expect(headers['x-client-version']).toBe(`extension-${version}`);
  await expect(panel.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  await expect.poll(() => stored(worker)).toBe(0);
  // The requests after it report nothing, and every one names the version.
  await expect.poll(() => sent.length).toBeGreaterThan(0);
  expect(sent.slice(1).map((h) => h['x-client-recognition-failures'] ?? null)).toEqual(sent.slice(1).map(() => null));
  expect(sent.map((h) => h['x-client-version'])).toEqual(sent.map(() => `extension-${version}`));
});
