import { expect, scenario, tabIdOf, test } from './fixtures';

test('voting signs in first, then sends the vote with the ID token (FR-VT-1, 16)', async ({ worker, xTab, openPanel }) => {
  // 13 Oct: none of this account's votes has been settled, so its line says that new accounts carry less weight.
  await scenario('new_account');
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
  await worker.evaluate(() => chrome.storage.local.set({ privacyAgreed: '1' }));
  const panel = await openPanel(`?tab=${tabId}&google=cancelled`);
  await panel.getByRole('button', { name: 'Real' }).click();
  await panel.getByRole('button', { name: 'Continue with Google' }).click();
  await expect(panel.locator('.ct-act')).toContainText('Sign-in cancelled. Your vote wasn’t sent.');
});

test('an account that has not agreed to the privacy notice sees it before its vote, and the vote counts after Agree (14b)', async ({ worker, xTab, openPanel }) => {
  await scenario('no_consent');
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  const sent: string[] = [];
  panel.on('request', (r) => {
    if (r.method() === 'POST' && /\/(vote|me\/consent)$/.test(r.url())) sent.push(new URL(r.url()).pathname.split('/').at(-1)!);
  });
  await expect(panel.locator('#verdict-title')).toBeVisible();
  await panel.getByRole('button', { name: 'Menu' }).click();
  await panel.getByRole('dialog', { name: 'Menu' }).getByRole('link', { name: 'Sign in' }).click();
  await panel.getByRole('button', { name: 'Use email' }).click();
  await panel.locator('#email').fill('sample.reader@example.com');
  await panel.locator('#password').fill('samplepassword');
  await panel.getByRole('button', { name: 'Sign in' }).click();
  await expect(panel.getByRole('dialog')).toHaveCount(0);
  await panel.getByRole('button', { name: 'Real' }).click();
  await expect(panel.getByRole('dialog', { name: 'Before you sign up' })).toBeVisible();
  expect(sent).toEqual([]);
  await panel.getByRole('button', { name: 'Agree and continue' }).click();
  await expect(panel.locator('.ct-act')).toContainText('You voted Real.');
  expect(sent).toEqual(['consent', 'vote']);
  expect((await worker.evaluate(() => chrome.storage.local.get('privacyAgreed'))).privacyAgreed).toBe('1');
});
