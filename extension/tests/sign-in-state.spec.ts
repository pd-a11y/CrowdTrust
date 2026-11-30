// The sign-in state arrives a moment after the panel starts, as Firebase's does (`late`, src/sidepanel/main.ts): the
// panel does not wait for it, its first check goes out without the token, and once the state is known the open result
// is read again with the reader's token, once. A reader signed out, and a state that doesn't come in time, cause no
// second request; a start that throws leaves a panel that works, signed out (`broken`).
import type { Page, Request } from '@playwright/test';
import { expect, tabIdOf, test } from './fixtures';

/** A request the panel's page sends to the API (the mock), not one of the service worker's. */
const fromPanel = (r: Request) => !r.serviceWorker() && r.frame().url().includes('/sidepanel.html') && r.url().startsWith('http://localhost:4010/') && r.method() !== 'OPTIONS';
/** GET /posts/{id}: the open result read again. */
const isPostRead = (r: Request) => r.method() === 'GET' && /\/posts\/[^/]+$/.test(new URL(r.url()).pathname);
/** Longer than STATE_WAIT_MS (shared/src/auth/port.ts). */
const NEVER = 60_000;
const VERDICT = 'Trust Index 51 out of 100: Uncertain';

/** Every request the panel sends from now on. */
function record(context: { on(event: 'request', listener: (r: Request) => void): unknown }) {
  const seen: Request[] = [];
  context.on('request', (r) => void (fromPanel(r) && seen.push(r)));
  return seen;
}

async function opened(panel: Page) {
  await expect(panel.locator('#verdict-title')).toHaveText(VERDICT);
}

test('a signed-in reader whose state arrives after the result: the first check goes without the token, then the result is read again with it, once', async ({ worker, xTab, openPanel, context }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const seen = record(context);
  const panel = await openPanel(`?tab=${tabId}&signed-in&late=2000`);
  await opened(panel);
  expect(seen[0]!.headers().authorization).toBeUndefined();
  await expect.poll(() => seen.filter(isPostRead).length, { timeout: 10_000 }).toBe(1);
  expect(seen.find(isPostRead)!.headers().authorization).toBe('Bearer mock-token-sample-google');
  await panel.waitForTimeout(1000);
  expect(seen.filter(isPostRead)).toHaveLength(1);
  await opened(panel);
});

test('a reader signed out, with the state late, causes no second request', async ({ worker, xTab, openPanel, context }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const seen = record(context);
  const panel = await openPanel(`?tab=${tabId}&late=400`);
  await opened(panel);
  await panel.waitForTimeout(1500);
  expect(seen.filter(isPostRead)).toHaveLength(0);
  expect(seen.every((r) => r.headers().authorization === undefined)).toBe(true);
});

test('a state that never comes in time leaves the panel checking the post, signed out, with no second request', async ({ worker, xTab, openPanel, context }) => {
  test.setTimeout(60_000);
  const tabId = await tabIdOf(worker, xTab.url());
  const seen = record(context);
  const panel = await openPanel(`?tab=${tabId}&signed-in&late=${NEVER}`);
  await opened(panel);
  // STATE_WAIT_MS (10 s) and a little more.
  await panel.waitForTimeout(11_000);
  expect(seen.filter(isPostRead)).toHaveLength(0);
  expect(seen.every((r) => r.headers().authorization === undefined)).toBe(true);
});

test('a start of the sign-in that throws leaves the panel checking the post, signed out', async ({ worker, xTab, openPanel, context }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const seen = record(context);
  const panel = await openPanel(`?tab=${tabId}&signed-in&broken`);
  await opened(panel);
  expect(seen.every((r) => r.headers().authorization === undefined)).toBe(true);
});
