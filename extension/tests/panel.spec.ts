import { expect, matches, POST_URL, scenario, tabIdOf, test, violations } from './fixtures';

test('with no post open, the panel shows New check (01)', async ({ openPanel }, info) => {
  const panel = await openPanel();
  await expect(panel.locator('h1')).toHaveText('New check');
  await expect(panel.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' })).toBeVisible();
  await matches(panel, '01-no-post-selected', info);
  expect(await violations(panel)).toEqual([]);
});

test('the toolbar on a post checks it with the page text (FR-CL-1, FR-CL-5)', async ({ worker, xTab, openPanel }, info) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  const sent = panel.waitForRequest((r) => r.url().endsWith('/checks') && r.method() === 'POST');
  await expect(panel.locator('#checking-title')).toHaveText('Checking this post…');
  await expect(panel.locator('.ct-post__handle')).toHaveText('@sample_city_news');
  expect((await sent).postDataJSON()).toEqual({ url: POST_URL, page_text: 'From next month all city buses will be free on weekends, the council confirmed today.' });
  await expect(panel.locator('#verdict-title')).toHaveText('Trust Index 51 out of 100: Uncertain');
  await matches(panel, '12-waiting-for-fact-check', info);
  expect(await violations(panel)).toEqual([]);
});

test('the toolbar icon shows the band (setIcon)', async ({ worker, xTab, openPanel }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.locator('#verdict-title')).toBeVisible();
  await expect.poll(() => worker.evaluate((id) => chrome.action.getTitle({ tabId: id }), tabId)).toBe('CrowdTrust: Trust Index 51, Uncertain');
});

test('right-click on a post checks that post (FR-CL-1)', async ({ worker, xTab, openPanel }) => {
  const panel = await openPanel();
  await expect(panel.locator('h1')).toHaveText('New check');
  await xTab.locator('[data-testid="tweetText"]').click({ button: 'right' });
  const tabId = await tabIdOf(worker, xTab.url());
  await worker.evaluate(async (id) => {
    const tab = await chrome.tabs.get(id);
    await (globalThis as unknown as { crowdtrust: { onMenuClick: (i: object, t: chrome.tabs.Tab) => Promise<void> } }).crowdtrust.onMenuClick({ menuItemId: 'check' }, tab);
  }, tabId);
  await expect(panel.locator('#verdict-title')).toHaveText('Trust Index 51 out of 100: Uncertain');
});

test('a score that changed since last view says so (13)', async ({ worker, xTab, openPanel }, info) => {
  await worker.evaluate(() => chrome.storage.local.set({ 'seen:x:1845000000000000000': 51, 'seen:index': ['x:1845000000000000000'] }));
  await scenario('after_fact_check');
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.locator('.ct-verdict__change')).toHaveText('Changed from 51 on 14 Oct 2026: fact-check published.');
  // Pass 7.8: the score without its fact-check takes its band word (blended_band).
  await expect(panel.locator('.ct-without')).toHaveText('Without the fact-check, it would be 51 (Uncertain).');
  await matches(panel, '13-score-changed', info);
});

test('the day of a correction: the change line names it, and voting is paused until the next day (system design 4.2.5)', async ({ worker, xTab, openPanel }) => {
  await worker.evaluate(() => chrome.storage.local.set({ 'seen:x:1845000000000000000': 10, 'seen:index': ['x:1845000000000000000'] }));
  await scenario('after_correction');
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.locator('#verdict-title')).toHaveText('Trust Index 51 out of 100: Uncertain');
  await expect(panel.locator('.ct-verdict__change')).toHaveText('Changed from 10 on 14 Oct 2026: fact-check removed.');
  await expect(panel.locator('.ct-act .ct-status')).toHaveText(['Fact-check removed. Voting reopens on 15 Oct 2026.']);
  await expect(panel.locator('.ct-vote')).toHaveCount(0);
  expect(await violations(panel)).toEqual([]);
});
