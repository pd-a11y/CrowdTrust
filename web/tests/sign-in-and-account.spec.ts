import { expect, test, type Page, type Route } from '@playwright/test';
import { myVotes20Nov, user, user20Nov } from '../../shared/mock/fixtures';
import type { User, VoteList } from '../../shared/src/api/types';
import { axe, home, matchesReference, overflowX, screenUrl, settled, tabOrder } from './helpers';

const CORS = { 'Access-Control-Allow-Origin': '*' };
const USER = JSON.stringify({ uid: 'sample-email', email: 'sample.reader@example.com', emailVerified: true, provider: 'password' });
const EMAIL = 'sample.reader@example.com';
const SIZES = [
  { width: 1280, height: 800 },
  { width: 390, height: 844 },
];

async function signIn(page: Page) {
  await page.goto('/');
  await page.evaluate((u) => sessionStorage.setItem('ct:fake-user', u), USER);
}

const loaded = (page: Page) => page.waitForFunction(() => document.documentElement.dataset.loaded === 'true');

/** The page's reads of `path` are answered by the test; what the browser asks before them goes to the mock. */
const reads = (page: Page, path: '/me' | '/me/votes', answer: (route: Route) => Promise<void>) =>
  page.route(`**${path}`, (route) => (route.request().method() === 'GET' ? answer(route) : route.fallback()));

/**
 * Account, signed in with email: the reader on 14 Oct, as the mock has it (26). Another day's account and votes are the
 * test's to answer: the mock is shared with the tests beside this one, so its scenario stays as it is.
 */
async function account(page: Page, day?: { me: User; votes: VoteList }) {
  if (day) {
    await reads(page, '/me', (route) => route.fulfill({ headers: CORS, json: day.me }));
    await reads(page, '/me/votes', (route) => route.fulfill({ headers: CORS, json: day.votes }));
  }
  await signIn(page);
  await page.goto('/account.html');
  await loaded(page);
}

/** 13 Oct, before the first vote (26c), and 20 Nov, when every kind of line is in the list (26d). */
const newAccount = (page: Page) => account(page, { me: user(), votes: { votes: [] } });
const votesSettled = (page: Page) => account(page, { me: user20Nov(), votes: myVotes20Nov() });

/** The home, then Sign in in its header (27). */
async function signInDialog(page: Page) {
  await page.goto('/');
  await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
  await page.getByRole('link', { name: 'Sign in' }).click();
  await expect(page.getByRole('dialog', { name: 'Sign in' })).toBeVisible();
}

/** 27 → Use email (27b) → Create an account: the privacy notice comes first, on a first sign-up (27c). */
async function privacyNotice(page: Page) {
  await signInDialog(page);
  await page.getByRole('button', { name: 'Use email' }).click();
  await page.getByRole('link', { name: 'Create an account' }).click();
  await expect(page.getByRole('dialog', { name: 'Before you sign up' })).toBeVisible();
}

/** 27c → Agree and continue: Create an account (27d), filled in as drawn. */
async function signUp(page: Page) {
  await privacyNotice(page);
  await page.getByRole('button', { name: 'Agree and continue' }).click();
  await expect(page.getByRole('dialog', { name: 'Create an account' })).toBeVisible();
  await page.locator('#email').fill(EMAIL);
  await page.locator('#password').fill('samplepassword');
  await page.locator('#password').blur();
}

/** 27b → Forgot password?: Reset your password (27f), filled in as drawn. */
async function reset(page: Page) {
  await signInDialog(page);
  await page.getByRole('button', { name: 'Use email' }).click();
  await page.getByRole('link', { name: 'Forgot password?' }).click();
  await expect(page.getByRole('dialog', { name: 'Reset your password' })).toBeVisible();
  await page.locator('#email').fill(EMAIL);
  await page.locator('#email').blur();
}

/** 29 draws the clause about a waiting vote, which the website can't know; the page leaves it out. */
const withoutVote = (ref: Page) =>
  ref.evaluate(() => {
    const line = document.querySelector('.ct-article > p:not([class])')!;
    line.textContent = line.textContent!.replace(': your vote for Real will count', '');
  });

const flows: Record<string, { reference: string; dialog?: boolean; fix?: (ref: Page) => Promise<unknown>; run: (page: Page) => Promise<void> }> = {
  '21b': {
    reference: 'web/21b-home-couldnt-read.html',
    run: async (page) => {
      await home(page);
      await page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' }).fill('https://x.com/sample_city_news/status/1845123456789012345');
      await page.getByRole('button', { name: 'Check' }).click();
      await expect(page.locator('#paste-error')).toBeVisible();
      await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
      // Focus is back in the box, which keeps its link; the screen is drawn at rest, with nothing focused.
      await page.locator('#paste').blur();
    },
  },
  '26': {
    reference: 'web/26-account.html',
    run: account,
  },
  '26b': {
    reference: 'web/26b-delete-account.html',
    dialog: true,
    run: async (page) => {
      await account(page);
      await page.getByRole('button', { name: 'Delete account' }).click();
      await expect(page.getByRole('dialog', { name: 'Delete your account?' })).toBeVisible();
      await page.evaluate(() => window.scrollTo(0, 0));
    },
  },
  '26c': {
    reference: 'web/26c-new-account.html',
    run: newAccount,
  },
  '26d': {
    reference: 'web/26d-votes-settled.html',
    run: votesSettled,
  },
  '27': {
    reference: 'web/27-sign-in.html',
    dialog: true,
    run: signInDialog,
  },
  '27b': {
    reference: 'web/27b-sign-in-email.html',
    dialog: true,
    run: async (page) => {
      await signInDialog(page);
      await page.getByRole('button', { name: 'Use email' }).click();
      await page.locator('#email').fill(EMAIL);
      await page.locator('#password').fill('samplepassword');
      await page.locator('#password').blur();
    },
  },
  '27c': {
    reference: 'web/27c-privacy-notice.html',
    dialog: true,
    run: privacyNotice,
  },
  '27d': {
    reference: 'web/27d-sign-up-email.html',
    dialog: true,
    run: signUp,
  },
  '27e': {
    reference: 'web/27e-verify-email.html',
    dialog: true,
    run: async (page) => {
      await signUp(page);
      await page.getByRole('button', { name: 'Create account' }).click();
      await expect(page.getByRole('dialog', { name: 'Verify your email' })).toBeVisible();
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    },
  },
  '27f': {
    reference: 'web/27f-reset-password.html',
    dialog: true,
    run: reset,
  },
  '27g': {
    reference: 'web/27g-check-email.html',
    dialog: true,
    run: async (page) => {
      await reset(page);
      await page.getByRole('button', { name: 'Send link' }).click();
      await expect(page.getByRole('dialog', { name: 'Check your email' })).toBeVisible();
      await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    },
  },
  '28': {
    reference: 'web/28-new-password.html',
    run: async (page) => {
      await page.goto('/new-password.html?mode=resetPassword&oobCode=sample-reset-code');
      await loaded(page);
      await page.locator('#password').fill('samplepassword');
      await page.locator('#password').blur();
    },
  },
  '28b': {
    reference: 'web/28b-password-saved.html',
    run: async (page) => {
      await page.goto('/new-password.html?mode=resetPassword&oobCode=sample-reset-code');
      await loaded(page);
      await page.locator('#password').fill('samplepassword');
      await page.getByRole('button', { name: 'Save password' }).click();
      await expect(page.getByRole('heading', { name: 'Password saved' })).toBeVisible();
    },
  },
  '28c': {
    reference: 'web/28c-link-expired.html',
    run: async (page) => {
      await page.goto('/new-password.html?mode=resetPassword&oobCode=old-code');
      await loaded(page);
    },
  },
  '29': {
    reference: 'web/29-email-verified.html',
    fix: withoutVote,
    run: async (page) => {
      await page.goto('/new-password.html?mode=verifyEmail&oobCode=sample-verify-code');
      await loaded(page);
    },
  },
  '29b': {
    reference: 'web/29b-verification-link-expired.html',
    run: async (page) => {
      await page.goto('/new-password.html?mode=verifyEmail&oobCode=old-code');
      await loaded(page);
    },
  },
};

for (const [name, { reference, dialog, fix, run }] of Object.entries(flows)) {
  for (const size of SIZES) {
    test(`${name} looks like its screen at ${size.width} px`, async ({ page }, info) => {
      await page.setViewportSize(size);
      await run(page);
      await settled(page);
      await matchesReference(page, null, reference, `${name}-${size.width}`, info, !dialog, fix);
    });
  }

  test(`${name} passes axe and fits at 360 px`, async ({ page }, info) => {
    await page.setViewportSize({ width: 360, height: 800 });
    await run(page);
    await settled(page);
    expect(await overflowX(page)).toBe(0);
    expect(await axe(page, info)).toEqual([]);
  });
}

for (const [name, run] of [
  ['26-account', account],
  ['26c-new-account', newAccount],
  ['26d-votes-settled', votesSettled],
] as const) {
  test(`${name} keeps the screen’s focus order`, async ({ page }) => {
    await page.goto(screenUrl(`web/${name}.html`));
    const expected = await tabOrder(page);
    await run(page);
    await settled(page);
    expect(await tabOrder(page)).toEqual(expected);
  });
}

test('Forgot password on the website sends the link (27b → 27f → 27g)', async ({ page }) => {
  await home(page);
  await page.getByRole('link', { name: 'Sign in' }).click();
  await page.getByRole('button', { name: 'Use email' }).click();
  await page.getByRole('link', { name: 'Forgot password?' }).click();
  await page.locator('#email').fill(EMAIL);
  await page.getByRole('button', { name: 'Send link' }).click();
  await expect(page.getByRole('dialog', { name: 'Check your email' })).toContainText(EMAIL);
});

test('27c: Read the privacy policy opens it in the same tab', async ({ page }) => {
  await privacyNotice(page);
  await page.getByRole('link', { name: 'Read the privacy policy' }).click();
  await expect(page).toHaveURL(/\/privacy\.html$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Privacy' })).toBeVisible();
});

test('27e: with no vote waiting, the line says signed-in votes count once the email is verified', async ({ page }) => {
  await signUp(page);
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByRole('dialog', { name: 'Verify your email' })).toContainText('Signed-in votes count once your email is verified.');
});

test('a dialog over the home closes on Escape and gives focus back to Sign in', async ({ page }) => {
  await signInDialog(page);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Sign in' })).toBeFocused();
});

test('29 names the email, and leaves out the vote it can’t know', async ({ page }) => {
  await page.goto('/new-password.html?mode=verifyEmail&oobCode=sample-verify-code');
  await loaded(page);
  await expect(page.locator('.ct-article__lead')).toHaveText(`${EMAIL} is verified.`);
  await expect(page.locator('main')).toContainText('Open the side panel and choose I’ve verified it. You can close this tab.');
  await expect(page.getByRole('button')).toHaveCount(0);
  await expect(page.locator('main .ct-button')).toHaveCount(0);
});

test('28c: Get a new link opens Reset your password', async ({ page }) => {
  await page.goto('/new-password.html?mode=resetPassword&oobCode=old-code');
  await loaded(page);
  await page.getByRole('link', { name: 'Get a new link' }).click();
  await expect(page.getByRole('dialog', { name: 'Reset your password' })).toBeVisible();
});

test('26 is there while Your votes are still read, with Sign out and Delete account; the votes come into their section', async ({ page }) => {
  await signIn(page);
  let release!: () => void;
  const released = new Promise<void>((r) => (release = r));
  await reads(page, '/me/votes', async (route) => {
    await released;
    await route.fallback();
  });
  await page.goto('/account.html');
  await expect(page.locator('.ct-account__email')).toHaveText(EMAIL);
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();
  await expect(page.locator('.ct-webaccount__votes')).toHaveText('Your votes');
  await page.getByRole('button', { name: 'Delete account' }).click();
  release();
  await loaded(page);
  await expect(page.getByRole('dialog', { name: 'Delete your account?' })).toBeVisible();
  await expect(page.locator('.ct-webaccount__votes .ct-needs__row')).not.toHaveCount(0);
});

/** The service is busy for longer than the client waits by itself, so it answers at once. */
const busy = (route: Route) => route.fulfill({ status: 503, headers: CORS, json: { code: 'service_unavailable', message: 'Test.', reason: null, retry_after: 30 } });

test('votes that can’t be read: 26 says so, and not that there are none', async ({ page }) => {
  await reads(page, '/me/votes', busy);
  await account(page);
  await expect(page.locator('.ct-webaccount__votes')).toHaveText('Your votesCrowdTrust is busy right now. Try again in a moment.');
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();
});

// Your vote weight (system design 4.1.6.8): the page waits for neither of its two reads, nor one for the other.
test('26 is there while the account is still read: the sentence comes into its block, under a dialog opened meanwhile', async ({ page }) => {
  let release!: () => void;
  const released = new Promise<void>((r) => (release = r));
  await reads(page, '/me', async (route) => {
    await released;
    await route.fallback();
  });
  await signIn(page);
  await page.goto('/account.html');
  await expect(page.locator('.ct-webaccount__votes .ct-needs__row')).toHaveCount(3);
  const weight = page.getByRole('region', { name: 'Your vote weight' });
  await expect(weight).toHaveText('Your vote weightHow your vote is weighted');
  await page.getByRole('button', { name: 'Delete account' }).click();
  release();
  await loaded(page);
  await expect(page.getByRole('dialog', { name: 'Delete your account?' })).toBeVisible();
  await expect(page.locator('.ct-weight__text')).toHaveText('None of your votes matched a published fact-check; 1 didn’t.');
});

for (const [what, answer] of [
  ['an account that can’t be read', busy],
  ['an answer without the record', (route: Route) => route.fulfill({ headers: CORS, json: { ...user(), record: undefined } })],
] as const) {
  test(`${what}: Your vote weight keeps its title and its link, and the votes are there`, async ({ page }, info) => {
    await reads(page, '/me', answer);
    await account(page);
    const weight = page.getByRole('region', { name: 'Your vote weight' });
    await expect(weight).toHaveText('Your vote weightHow your vote is weighted');
    await expect(page.locator('.ct-webaccount__votes .ct-needs__row')).toHaveCount(3);
    await expect(page.getByRole('alert')).toHaveCount(0);
    expect(await axe(page, info)).toEqual([]);
    await weight.getByRole('link', { name: 'How your vote is weighted' }).click();
    await expect(page).toHaveURL(/\/how-it-works\.html#evidence$/);
  });
}

test('Your votes rows open the post', async ({ page }) => {
  await account(page);
  await page.locator('.ct-needs__link').last().click();
  await expect(page).toHaveURL(/result\.html\?post=x%3A1845000000000000000/);
  await expect(page.locator('#verdict-title')).toBeVisible();
});
