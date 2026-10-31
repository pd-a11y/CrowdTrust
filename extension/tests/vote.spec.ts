import { expect, tabIdOf, test } from './fixtures';

test('voting signs in first, then sends the vote with the ID token (FR-VT-1, 16)', async ({ worker, xTab, openPanel }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  const votes: { auth: string | null; body: unknown }[] = [];
  panel.on('request', (r) => {
    if (r.url().endsWith('/vote')) votes.push({ auth: r.headers().authorization ?? null, body: r.postDataJSON() });
  });
  await panel.getByRole('button', { name: 'Real' }).click();
  await expect(panel.getByRole('dialog', { name: 'Sign in to vote' })).toBeVisible();
  await panel.getByRole('button', { name: 'Continue with Google' }).click();
  await expect(panel.getByRole('dialog', { name: 'Before you sign up' })).toBeVisible();
  expect(votes).toEqual([]);
  await panel.getByRole('button', { name: 'Agree and continue' }).click();
  await expect(panel.locator('.ct-act')).toContainText('You voted Real. New accounts carry less weight.');
  expect(votes).toEqual([{ auth: 'Bearer mock-token-sample-google', body: { vote: 'real' } }]);
  await expect(panel.locator('.ct-reason').nth(2)).toContainText('7% weight');
});

test('Escape closes the sheet and returns focus to the vote button', async ({ worker, xTab, openPanel }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await panel.getByRole('button', { name: 'Fake' }).focus();
  await panel.keyboard.press('Enter');
  await expect(panel.getByRole('dialog', { name: 'Sign in to vote' })).toBeVisible();
  await panel.keyboard.press('Escape');
  await expect(panel.getByRole('dialog')).toHaveCount(0);
  await expect(panel.getByRole('button', { name: 'Fake' })).toBeFocused();
});

test('a closed Google window shows Sign-in cancelled (14e2)', async ({ worker, xTab, openPanel }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  await worker.evaluate(() => chrome.storage.local.set({ privacyAgreed: true }));
  const panel = await openPanel(`?tab=${tabId}&google=cancelled`);
  await panel.getByRole('button', { name: 'Real' }).click();
  await panel.getByRole('button', { name: 'Continue with Google' }).click();
  await expect(panel.locator('.ct-act')).toContainText('Sign-in cancelled. Your vote wasn’t sent.');
});
