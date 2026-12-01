import { expect, newTabLink, tabIdOf, test, WEB } from './fixtures';

test('over a result the Menu starts with Check another post and ends with Report a problem (FR-CL-8)', async ({ worker, xTab, openPanel }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.locator('#verdict-title')).toBeVisible();
  await panel.getByRole('button', { name: 'Menu' }).click();
  const menu = panel.getByRole('dialog', { name: 'Menu' });
  await expect(menu.getByRole('link')).toHaveText(['Check another post', 'Sign in', 'How it works, opens in a new tab', 'Privacy, opens in a new tab', 'Report a problem']);
  // The two new-tab rows go to the website: How it works (23) and, since Pass 7.7, the privacy policy (30).
  await expect(newTabLink(menu, 'How it works')).toHaveAttribute('href', `${WEB}/how-it-works.html`);
  await expect(newTabLink(menu, 'Privacy')).toHaveAttribute('href', `${WEB}/privacy.html`);
  await menu.getByRole('link', { name: 'Report a problem' }).click();
  const report = panel.getByRole('dialog', { name: 'Report a problem' });
  await expect(report).toBeVisible();
  await expect(report.getByRole('radio', { name: 'The fact-check is about a different claim' })).toHaveCount(0);
  await report.getByRole('radio', { name: 'Something else' }).check();
  await panel.locator('#report-details').fill('The date looks wrong.');
  const sent = panel.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/reports'));
  await report.getByRole('button', { name: 'Send report' }).click();
  expect((await sent).postDataJSON()).toEqual({ option: 'other', note: 'The date looks wrong.' });
  await expect(panel.getByRole('dialog', { name: 'Report sent' })).toBeVisible();
  await panel.getByRole('button', { name: 'Done' }).click();
  await expect(panel.getByRole('dialog')).toHaveCount(0);
  await expect(panel.getByRole('button', { name: 'Menu' })).toBeFocused();
});

test('Check another post in the Menu opens the paste box', async ({ worker, xTab, openPanel }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.locator('#verdict-title')).toBeVisible();
  await panel.getByRole('button', { name: 'Menu' }).click();
  await panel.getByRole('link', { name: 'Check another post' }).click();
  await expect(panel.locator('h1')).toHaveText('New check');
  await expect(panel.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' })).toBeFocused();
});

test('Clear data on this device forgets the last scores seen and leaves you signed in (19d)', async ({ worker, xTab, openPanel }) => {
  await worker.evaluate(() => chrome.storage.local.set({ 'seen:x:1': 51, 'seen:index': ['x:1'], privacyAgreed: '1' }));
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.locator('#verdict-title')).toBeVisible();
  await panel.getByRole('button', { name: 'Menu' }).click();
  await panel.getByRole('link', { name: 'Sign in' }).click();
  await panel.getByRole('button', { name: 'Continue with Google' }).click();
  await expect(panel.getByRole('dialog')).toHaveCount(0);
  await panel.getByRole('button', { name: 'Menu' }).click();
  await panel.getByRole('link', { name: 'Account' }).click();
  await expect(panel.locator('.ct-appbar__title')).toHaveText('Account');
  await panel.getByRole('button', { name: 'Clear data on this device' }).click();
  await expect(panel.locator('.ct-account__done')).toHaveText('Data on this device cleared.');
  await expect(panel.locator('.ct-account__email')).toHaveText('sample.reader@example.com');
  const left = await worker.evaluate(() => chrome.storage.local.get(null));
  expect(Object.keys(left).filter((k) => k.startsWith('seen:'))).toEqual([]);
  expect(left.privacyAgreed).toBe('1');
});

// A check takes seconds, and its screen has the Menu: the check's answer does not take an open sheet away.
test('a sheet opened while a check runs stays, with what is typed in it; closed, the result is there and Menu has the focus', async ({ context, worker, xTab, openPanel }) => {
  let answer!: () => void;
  const answered = new Promise<void>((r) => (answer = r));
  let ended!: () => void;
  const sent = new Promise<void>((r) => (ended = r));
  await context.route('http://localhost:4010/checks', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    const response = await route.fetch();
    await answered;
    await route.fulfill({ response });
    ended();
  });
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.locator('#checking-title')).toHaveText('Checking this post…');
  await panel.getByRole('button', { name: 'Menu' }).click();
  await panel.getByRole('dialog', { name: 'Menu' }).getByRole('link', { name: 'Sign in' }).click();
  await panel.getByRole('button', { name: 'Use email' }).click();
  await panel.locator('#email').fill('sample.reader@example.com');
  await panel.locator('#password').pressSequentially('sample');
  answer();
  await sent;
  // The panel has had the answer for a moment: what it would draw, it has drawn.
  await panel.waitForTimeout(500);
  await expect(panel.locator('#email')).toHaveValue('sample.reader@example.com');
  await expect(panel.locator('#password')).toBeFocused();
  await panel.keyboard.type('password');
  await expect(panel.locator('#password')).toHaveValue('samplepassword');
  await panel.keyboard.press('Escape');
  await expect(panel.getByRole('dialog')).toHaveCount(0);
  await expect(panel.locator('#verdict-title')).toHaveText('Trust Index 51 out of 100: Uncertain');
  await expect(panel.getByRole('button', { name: 'Menu' })).toBeFocused();
  await expect(panel.getByRole('button', { name: 'Menu' })).toHaveAttribute('aria-expanded', 'false');
});
