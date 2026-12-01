// UI Pass 7.9.1 in the side panel: Enter in the paste box checks (js/ct.js); a private post gives 04c; a post that can't
// be checked gives 20c, and no connection 20d; Which words mattered asks the API; every Privacy link opens the
// website's privacy page (30) in a new tab.
import type { Request } from '@playwright/test';
import { texts, urls } from '../../shared/mock/fixtures';
import { expect, matches, newTabLink, opensInNewTab, POST_URL, requests, resetRequests, scenario, tabIdOf, test, violations, WEB, xPostPage } from './fixtures';

const PASTE = 'Paste a link to a post, or the text itself';
const PRIVACY = `${WEB}/privacy.html`;
const PRIVATE_TEXT = 'Only my followers can see this.';
const isCheck = (r: Request) => r.method() === 'POST' && r.url().endsWith('/checks');

test('Enter in the paste box checks, Shift+Enter starts a new line, and Ctrl+Enter checks once (01, 11)', async ({ openPanel }) => {
  const panel = await openPanel();
  const box = panel.getByRole('textbox', { name: PASTE });
  await expect(box).toHaveAttribute('enterkeyhint', 'go');
  await expect(box).toHaveAccessibleDescription('Paste public posts only. Pasted text is stored with its result. Press Enter to check. Shift and Enter starts a new line.');
  const checks: unknown[] = [];
  panel.on('request', (r) => {
    if (isCheck(r)) checks.push(r.postDataJSON());
  });
  await box.fill('From next month');
  await box.press('Shift+Enter');
  await expect(box).toHaveValue('From next month\n');
  expect(checks).toEqual([]);
  await box.fill(texts.buses);
  await box.press('Enter');
  await expect(panel.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  expect(checks).toEqual([{ text: texts.buses }]);
  // The box's keys are js/ct.js's alone: Ctrl+Enter sends one check, not a second one from the panel.
  await panel.getByRole('button', { name: 'Check another post' }).click();
  await box.fill(texts.buses);
  await box.press('Control+Enter');
  await expect(panel.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  expect(checks).toEqual([{ text: texts.buses }, { text: texts.buses }]);
});

test('the toolbar on a private post gives 04c, with no paste box, and Check another post opens 01', async ({ context, worker, openPanel }, info) => {
  await context.route(urls.private, (route) => route.fulfill({ contentType: 'text/html', body: xPostPage('sample_locked_account', '1845345678901234567', PRIVATE_TEXT) }));
  const page = await context.newPage();
  await page.goto(urls.private);
  const tabId = await tabIdOf(worker, urls.private);
  const sent = context.waitForEvent('request', isCheck);
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.getByRole('heading', { name: 'This post is private' })).toBeVisible();
  // The page text goes with the link, as for any post; for a private post the server discards it (NFR-PR-3).
  expect((await sent).postDataJSON()).toEqual({ url: urls.private, page_text: PRIVATE_TEXT });
  await expect(panel.locator('.ct-message__body')).toHaveText('CrowdTrust reads public posts only, so it can’t check this one.');
  await expect(panel.getByRole('textbox')).toHaveCount(0);
  await matches(panel, '04c-post-is-private', info);
  expect(await violations(panel)).toEqual([]);
  // Nothing was scored, so the toolbar icon shows no band.
  expect(await worker.evaluate((id) => chrome.action.getTitle({ tabId: id }), tabId)).toBe('Check with CrowdTrust');
  await panel.getByRole('button', { name: 'Check another post' }).click();
  await expect(panel.locator('h1')).toHaveText('New check');
  await expect(panel.getByRole('textbox', { name: PASTE })).toBeFocused();
  await expect(panel.getByRole('textbox', { name: PASTE })).toHaveValue('');
});

test('the toolbar on a post that can’t be checked gives 20c: no Try again, and Check another post empties the box (check_failed)', async ({ worker, xTab, openPanel }) => {
  await scenario('check_failed');
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  const box = panel.getByRole('textbox', { name: PASTE });
  // After the toolbar or a right-click there is no text to change, so the alert ends at “won’t help.”
  await expect(panel.getByRole('alert')).toHaveText('CrowdTrust can’t check this post. The service is working, so trying again won’t help.');
  await expect(box).toHaveValue(POST_URL);
  await expect(panel.getByRole('button', { name: 'Try again' })).toHaveCount(0);
  await panel.getByRole('button', { name: 'Check another post' }).click();
  await expect(panel.locator('h1')).toHaveText('New check');
  await expect(box).toHaveValue('');
  await expect(box).toBeFocused();
});

test('pasted text that can’t be checked stays in the box as 20c draws it, and once changed it can be checked (check_failed)', async ({ openPanel }, info) => {
  await scenario('check_failed');
  const panel = await openPanel();
  const box = panel.getByRole('textbox', { name: PASTE });
  await box.fill(texts.buses);
  await box.press('Enter');
  await expect(panel.getByRole('alert')).toHaveText('CrowdTrust can’t check this post. The service is working, so trying again won’t help. Change the text, or check another post.');
  await expect(box).toHaveValue(texts.buses);
  await matches(panel, '20c-check-failed', info);
  expect(await violations(panel)).toEqual([]);
  // Changed, it is another post: the alert goes and the button is Check.
  await box.fill(`${texts.buses} From Monday?`);
  await expect(panel.getByRole('alert')).toHaveCount(0);
  await expect(panel.getByRole('button', { name: 'Check another post' })).toHaveCount(0);
  await expect(panel.getByRole('button', { name: 'Check', exact: true })).toBeVisible();
});

test('with no connection the text stays in the box as 20d draws it, and Try again checks it (no_connection)', async ({ openPanel }, info) => {
  await scenario('no_connection');
  await resetRequests();
  const panel = await openPanel();
  const box = panel.getByRole('textbox', { name: PASTE });
  await box.fill(texts.buses);
  await box.press('Enter');
  // The client tries three times more by itself, for at most 10.5 s (system design B.4).
  await expect(panel.getByRole('alert')).toHaveText('Can’t reach CrowdTrust. Your text is kept. Check your connection, then try again.', { timeout: 20_000 });
  expect(await requests()).toEqual({ 'POST /checks': 4 });
  await expect(box).toHaveValue(texts.buses);
  await matches(panel, '20d-no-connection', info);
  await scenario('normal');
  await panel.getByRole('button', { name: 'Try again' }).click();
  await expect(panel.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
});

test('Which words mattered asks the API for the post’s words and shows them, and opened again asks again (16f)', async ({ worker, xTab, openPanel }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.locator('#verdict-title')).toBeVisible();
  const asks: string[] = [];
  panel.on('request', (r) => {
    if (r.method() === 'GET' && r.url().endsWith('/explanation')) asks.push(decodeURIComponent(r.url()));
  });
  await panel.getByRole('link', { name: 'How this score was built' }).click();
  await expect(panel.locator('.ct-appbar__title')).toHaveText('How this score was built');
  const toggle = panel.locator('.ct-words__toggle');
  await expect(toggle).toHaveAccessibleName('Which words mattered');
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await toggle.click();
  await expect(toggle).toHaveAccessibleName('Hide words');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  const words = panel.locator('#words .ct-word__text');
  await expect(words).toHaveText(['council', 'confirmed', 'today', 'all', 'free']);
  await expect(panel.locator('#words .ct-words__label')).toHaveText(['Reads more like true posts, largest first', 'Reads more like false posts, largest first']);
  // On the API origin, which the manifest's host permission covers (system design B.6).
  expect(asks).toEqual(['http://localhost:4010/posts/x:1845000000000000000/explanation']);
  // Nothing is kept: closed, then opened again, the section asks again.
  await toggle.click();
  await expect(panel.locator('#words')).toBeHidden();
  await expect(toggle).toHaveAccessibleName('Which words mattered');
  await toggle.click();
  await expect(words).toHaveText(['council', 'confirmed', 'today', 'all', 'free']);
  expect(asks).toHaveLength(2);
});

test('Privacy in the Menu and on the account page opens the website’s privacy page in a new tab (25, 19)', async ({ worker, xTab, openPanel }) => {
  await worker.evaluate(() => chrome.storage.local.set({ privacyAgreed: '1' }));
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await expect(panel.locator('#verdict-title')).toBeVisible();
  await panel.getByRole('button', { name: 'Menu' }).click();
  const menu = panel.getByRole('dialog', { name: 'Menu' });
  await opensInNewTab(panel, newTabLink(menu, 'Privacy'), PRIVACY);
  await menu.getByRole('link', { name: 'Sign in' }).click();
  await panel.getByRole('button', { name: 'Continue with Google' }).click();
  await expect(panel.getByRole('dialog')).toHaveCount(0);
  await panel.getByRole('button', { name: 'Menu' }).click();
  await panel.getByRole('link', { name: 'Account' }).click();
  await expect(panel.locator('.ct-appbar__title')).toHaveText('Account');
  await opensInNewTab(panel, newTabLink(panel, 'Privacy'), PRIVACY);
});

test('Read the privacy policy in the privacy notice opens the website’s privacy page in a new tab (14b)', async ({ worker, xTab, openPanel }) => {
  const tabId = await tabIdOf(worker, xTab.url());
  const panel = await openPanel(`?tab=${tabId}`);
  await panel.getByRole('button', { name: 'Real' }).click();
  await panel.getByRole('button', { name: 'Continue with Google' }).click();
  const notice = panel.getByRole('dialog', { name: 'Before you sign up' });
  await expect(notice.getByText('Sign-in is run by Google in the United States. Everything else is stored in Singapore.')).toBeVisible();
  await opensInNewTab(panel, newTabLink(notice, 'Read the privacy policy'), PRIVACY);
  await expect(notice).toBeVisible();
});
