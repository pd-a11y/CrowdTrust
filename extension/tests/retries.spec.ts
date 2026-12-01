// The two timing tests of system design 4.3.2, the client's own retries and how long it polls (4.1.3, B.4, B.5), in the
// side panel. The mock plays the service and the hosting platform and counts what it is asked.
import type { Worker } from '@playwright/test';
import { ids, texts, urls } from '../../shared/mock/fixtures';
import { expect, POST_URL, resetRequests, requests, scenario, tabIdOf, test } from './fixtures';

const PASTE = 'Paste a link to a post, or the text itself';
const BUSY = 'CrowdTrust is busy right now. Your text is kept. Try again in a moment.';
const VERDICT_B = 'Trust Index 51 out of 100: Uncertain';
/** The three waits come to 10.5 s at the most. */
const WAITS = { timeout: 20_000 };

/** What the toolbar icon and the context menu do: the post is left for the panel (src/background). */
const tap = (worker: Worker, tabId: number, url: string) =>
  worker.evaluate(
    ([id, link]) => chrome.storage.session.set({ pendingCheck: { tabId: id, post: { url: link, page_text: null, handle: null, date: null }, at: Date.now() } }),
    [tabId, url] as const,
  );

test('post A’s answer is 3 s late and B is tapped straight after A: the panel shows only B (4.3.2)', async ({ context, worker, xTab, openPanel }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel();
  await expect(panel.locator('h1')).toHaveText('New check');
  let late = false;
  let shown!: () => void;
  const bShown = new Promise<void>((r) => (shown = r));
  const asked: string[] = [];
  await context.route('http://localhost:4010/checks', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    const { url } = route.request().postDataJSON() as { url: string };
    asked.push(url);
    if (url !== urls.a) return route.fallback();
    const answer = await route.fetch();
    // 3 s, and on a slow machine until B is shown.
    await Promise.all([new Promise((r) => setTimeout(r, 3000)), bShown]);
    // Called off by then: the answer has nowhere to go.
    await route.fulfill({ response: answer }).catch(() => undefined);
    late = true;
  });
  await tap(worker, tabId, urls.a);
  await expect.poll(() => asked).toEqual([urls.a]);
  await tap(worker, tabId, urls.b);
  await expect(panel.locator('#verdict-title')).toHaveText(VERDICT_B);
  shown();
  await expect.poll(() => late, { timeout: 10_000 }).toBe(true);
  await expect(panel.locator('#verdict-title')).toHaveText(VERDICT_B);
  await expect(panel.locator('.ct-post__handle')).toHaveText('@sample_city_news');
  expect(asked).toEqual([urls.a, urls.b]);
});

test('repeated taps on Real while the vote is out: the mock gets one vote (4.3.2)', async ({ context, worker, xTab, openPanel }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}&signed-in`);
  await expect(panel.locator('#verdict-title')).toHaveText(VERDICT_B);
  await resetRequests();
  const vote = `POST /posts/${ids.b}/vote`;
  // The mock's answer is held until the last tap.
  let release!: () => void;
  const released = new Promise<void>((r) => (release = r));
  await context.route('http://localhost:4010/posts/*/vote', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    const response = await route.fetch();
    await released;
    await route.fulfill({ response });
  });
  const real = panel.getByRole('button', { name: 'Real' });
  const fake = panel.getByRole('button', { name: 'Fake' });
  await real.evaluate((button: HTMLElement) => [1, 2, 3].forEach(() => button.click()));
  await fake.evaluate((button: HTMLElement) => button.click());
  await expect.poll(async () => (await requests())[vote]).toBe(1);
  await real.evaluate((button: HTMLElement) => [1, 2, 3].forEach(() => button.click()));
  release();
  await expect(panel.locator('.ct-act')).toContainText('You voted Real.');
  expect((await requests())[vote]).toBe(1);
});

test('the same post tapped again while it is checked sends no second check (B.5)', async ({ worker, xTab, openPanel }) => {
  await scenario('slow');
  await resetRequests();
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.locator('#checking-title')).toHaveText('Checking this post…');
  await expect.poll(async () => (await requests())['POST /checks']).toBe(1);
  for (const url of [POST_URL, `${POST_URL}?s=20`, POST_URL.replace('x.com', 'twitter.com')]) {
    await tap(worker, tabId, url);
    // The panel takes what was left for it, and stays at its check.
    await expect.poll(() => worker.evaluate(async () => 'pendingCheck' in (await chrome.storage.session.get('pendingCheck')))).toBe(false);
  }
  await expect(panel.locator('.ct-post__handle')).toHaveText('@sample_city_news');
  await scenario('normal');
  await expect(panel.locator('#verdict-title')).toHaveText(VERDICT_B);
  expect((await requests())['POST /checks']).toBe(1);
});

for (const [name, asked] of [['busy_once', 2], ['platform_busy', 3]] as const) {
  test(`${name}: the result comes without the reader doing anything, after ${asked} requests (B.4)`, async ({ worker, xTab, openPanel }) => {
    await scenario(name);
    await resetRequests();
    const tabId = await tabIdOf(worker, xTab.url());
    const panel = await openPanel(`?tab=${tabId}`);
    await expect(panel.locator('#verdict-title')).toHaveText(VERDICT_B, WAITS);
    await expect(panel.getByRole('alert')).toHaveCount(0);
    expect(await requests()).toEqual({ 'POST /checks': asked });
  });
}

test('platform_full: after the waits the panel says busy (20), with exactly four requests (B.4)', async ({ openPanel }) => {
  await scenario('platform_full');
  await resetRequests();
  const panel = await openPanel();
  const box = panel.getByRole('textbox', { name: PASTE });
  await box.fill(texts.buses);
  await box.press('Enter');
  await expect(panel.getByRole('alert')).toHaveText(BUSY, WAITS);
  await expect(box).toHaveValue(texts.buses);
  expect(await requests()).toEqual({ 'POST /checks': 4 });
  await scenario('normal');
  await panel.getByRole('button', { name: 'Try again' }).click();
  await expect(panel.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  expect(await requests()).toEqual({ 'POST /checks': 5 });
});

test('a check that stays running: busy (20) after 30 s, with the text kept (4.2.2)', async ({ openPanel }) => {
  await scenario('slow');
  await resetRequests();
  const panel = await openPanel();
  await panel.clock.install();
  const box = panel.getByRole('textbox', { name: PASTE });
  await box.fill(texts.buses);
  await box.press('Enter');
  await expect(panel.locator('#checking-title')).toHaveText('Checking this post…');
  await expect.poll(async () => (await requests())['POST /checks']).toBe(1);
  await expect(async () => {
    await panel.clock.runFor(1000);
    await expect(panel.getByRole('alert')).toHaveText(BUSY, { timeout: 100 });
  }).toPass({ timeout: 25_000, intervals: [50] });
  await expect(box).toHaveValue(texts.buses);
  const polls = Object.entries(await requests()).filter(([request]) => request.startsWith('GET /checks/'));
  expect(polls).toHaveLength(1);
  expect(polls[0]![1]).toBeLessThanOrEqual(30);
  await panel.clock.runFor(60_000);
  expect(Object.entries(await requests()).filter(([request]) => request.startsWith('GET /checks/'))).toEqual(polls);
});
