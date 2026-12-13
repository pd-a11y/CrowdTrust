// A voter's private record in the side panel (system design 4.1.6.8): Your vote weight on Account and the line under each
// of Your votes, on the three days the mock plays, each page against its screen: 14 Oct (19 to 19d), 13 Oct, before the
// first vote (19e, 19c3), and 20 Nov, when every kind of line is in the list (19f, 19c2).
import type { Page } from '@playwright/test';
import { expect, matches, newTabLink, opensInNewTab, scenario, test, violations, WEB } from './fixtures';

/** Account, from the Menu, signed in with email as the screens draw it. */
async function account(openPanel: () => Promise<Page>) {
  const panel = await openPanel();
  await panel.getByRole('button', { name: 'Menu' }).click();
  await panel.getByRole('dialog', { name: 'Menu' }).getByRole('link', { name: 'Sign in' }).click();
  await panel.getByRole('button', { name: 'Use email' }).click();
  await panel.locator('#email').fill('sample.reader@example.com');
  await panel.locator('#password').fill('samplepassword');
  await panel.getByRole('button', { name: 'Sign in' }).click();
  await expect(panel.getByRole('dialog')).toHaveCount(0);
  await panel.getByRole('button', { name: 'Menu' }).click();
  await panel.getByRole('dialog', { name: 'Menu' }).getByRole('link', { name: 'Account' }).click();
  await expect(title(panel)).toHaveText('Account');
  return panel;
}

const title = (panel: Page) => panel.locator('.ct-appbar__title');
const weight = (panel: Page) => panel.getByRole('region', { name: 'Your vote weight' });
const sentence = (panel: Page) => weight(panel).locator('.ct-weight__text');
const settled = (panel: Page) => panel.locator('.ct-needs__settle');

/**
 * The page as its screen draws it, at rest, and through axe: nothing focused, and the pointer in the empty corner of
 * the app bar, since the row now under the last click would be drawn with its hover line.
 */
async function drawn(panel: Page, screen: string, info: Parameters<typeof matches>[2]) {
  await panel.mouse.move(359, 1);
  await panel.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await matches(panel, screen, info);
  expect(await violations(panel)).toEqual([]);
}

test('Account and Your votes on 14 Oct: one vote has been settled, and two wait (19, 19b, 19c, 19d)', async ({ openPanel }, info) => {
  const panel = await account(openPanel);
  await expect(sentence(panel)).toHaveText('None of your votes matched a published fact-check; 1 didn’t.');
  await drawn(panel, '19-account', info);
  await opensInNewTab(panel, newTabLink(weight(panel), 'How your vote is weighted'), `${WEB}/how-it-works.html#evidence`);

  await panel.getByRole('link', { name: 'Your votes' }).click();
  await expect(title(panel)).toHaveText('Your votes');
  await expect(settled(panel)).toHaveText(['Waiting for a fact-check.', 'Waiting for a fact-check.', 'Didn’t match the fact-check.']);
  await drawn(panel, '19c-your-votes', info);

  // Back gives the account page again, with the sentence.
  await panel.getByRole('link', { name: 'Back' }).click();
  await expect(title(panel)).toHaveText('Account');
  await expect(sentence(panel)).toBeVisible();
  await panel.getByRole('button', { name: 'Delete account' }).click();
  await expect(panel.getByRole('dialog', { name: 'Delete your account?' })).toBeVisible();
  await drawn(panel, '19b-delete-account', info);
  await panel.keyboard.press('Escape');
  await expect(panel.getByRole('dialog')).toHaveCount(0);

  // What this device keeps is cleared; the record is the account's, so it stays.
  await panel.getByRole('button', { name: 'Clear data on this device' }).click();
  await expect(panel.locator('.ct-account__done')).toBeVisible();
  await drawn(panel, '19d-data-cleared', info);
});

test('before the first vote: Account says how weight starts and grows, and Your votes says where votes will be (19e, 19c3)', async ({ openPanel }, info) => {
  await scenario('new_account');
  const panel = await account(openPanel);
  await expect(sentence(panel)).toHaveText('New accounts start with a small weight. It grows when a vote of yours matches a published fact-check.');
  await drawn(panel, '19e-new-account', info);
  await panel.getByRole('link', { name: 'Your votes' }).click();
  await expect(title(panel)).toHaveText('Your votes');
  await expect(panel.locator('main')).toHaveText('You haven’t voted on a post yet. Posts you vote on appear here, newest first.Only you see this list.');
  await drawn(panel, '19c3-no-votes-yet', info);
});

test('on 20 Nov: two votes matched and one didn’t, and Your votes shows every way a vote can stand (19f, 19c2)', async ({ openPanel }, info) => {
  await scenario('votes_settled');
  const panel = await account(openPanel);
  await expect(sentence(panel)).toHaveText('2 of your votes matched published fact-checks; 1 didn’t.');
  await drawn(panel, '19f-votes-settled', info);
  await panel.getByRole('link', { name: 'Your votes' }).click();
  await expect(title(panel)).toHaveText('Your votes');
  await expect(settled(panel)).toHaveText([
    'Waiting for a fact-check.',
    'Not counted for your weight.',
    'No fact-check found.',
    'Matched the fact-check.',
    'Matched the fact-check.',
    'Didn’t match the fact-check.',
  ]);
  await drawn(panel, '19c2-your-votes-settled', info);

  // The row whose vote didn't match opens a post whose fact-check says the other side.
  await panel.locator('.ct-needs__link').last().click();
  await expect(panel.locator('#verdict-title')).toHaveText('Trust Index 10 out of 100: Fake');
});

test('when the account can’t be read, the block keeps its title and its link, and the rest of the page works', async ({ context, openPanel }) => {
  // Busy for longer than the client waits by itself, so it answers at once.
  await context.route('http://localhost:4010/me', (route) =>
    route.request().method() === 'GET' ? route.fulfill({ status: 503, json: { code: 'service_unavailable', message: 'Test.', reason: null, retry_after: 30 } }) : route.fallback(),
  );
  const read = context.waitForEvent('response', (r) => r.request().method() === 'GET' && r.url() === 'http://localhost:4010/me');
  const panel = await account(openPanel);
  await read;
  await expect(weight(panel)).toHaveText('Your vote weightHow your vote is weighted, opens in a new tab');
  expect(await violations(panel)).toEqual([]);
  await panel.getByRole('link', { name: 'Your votes' }).click();
  await expect(settled(panel)).toHaveCount(3);
});
