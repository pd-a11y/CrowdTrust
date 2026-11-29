// What the website sends with every request to the API: its version (system design 4.1.3), and never a count of
// recognition failures, since it has no recognition, only the paste box (table 4.10).
import { expect, test } from '@playwright/test';
import { texts } from '../../shared/mock/fixtures';
import { home } from './helpers';

test('every request names the website’s version, and none reports recognition failures', async ({ page }) => {
  const sent: Record<string, string>[] = [];
  page.on('request', (r) => {
    if (r.url().startsWith('http://localhost:4010/') && r.method() !== 'OPTIONS') void r.allHeaders().then((h) => sent.push(h));
  });
  const checked = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/checks'));
  await home(page);
  await page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' }).fill(texts.buses);
  await page.getByRole('button', { name: 'Check' }).click();
  // A test build has no commit, so its version is `web-test` (buildCommit in shared/vite/vite-base.mjs).
  expect((await (await checked).allHeaders())['x-client-version']).toBe('web-test');
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  await expect.poll(() => sent.length).toBeGreaterThan(1);
  expect(sent.map((h) => h['x-client-version']?.startsWith('web-'))).toEqual(sent.map(() => true));
  expect(sent.filter((h) => 'x-client-recognition-failures' in h)).toEqual([]);
});
