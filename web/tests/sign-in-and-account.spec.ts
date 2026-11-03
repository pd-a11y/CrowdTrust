import { expect, test, type Page } from '@playwright/test';
import { axe, matchesReference, overflowX, settled } from './helpers';

const USER = JSON.stringify({ uid: 'sample-email', email: 'sample.reader@example.com', emailVerified: true, provider: 'password' });
const SIZES = [
  { width: 1280, height: 800 },
  { width: 390, height: 844 },
];

async function signIn(page: Page) {
  await page.goto('/');
  await page.evaluate((u) => sessionStorage.setItem('ct:fake-user', u), USER);
}

const loaded = (page: Page) => page.waitForFunction(() => document.documentElement.dataset.loaded === 'true');

const flows: Record<string, { reference: string; dialog?: boolean; run: (page: Page) => Promise<void> }> = {
  '21b': {
    reference: 'web/21b-home-couldnt-read.html',
    run: async (page) => {
      await page.goto('/');
      await page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' }).fill('https://x.com/sample_city_news/status/1845123456789012345');
      await page.getByRole('button', { name: 'Check' }).click();
      await expect(page.locator('#paste-error')).toBeVisible();
      await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
    },
  },
  '26': {
    reference: 'web/26-account.html',
    run: async (page) => {
      await signIn(page);
      await page.goto('/account.html');
      await loaded(page);
    },
  },
  '26b': {
    reference: 'web/26b-delete-account.html',
    dialog: true,
    run: async (page) => {
      await signIn(page);
      await page.goto('/account.html');
      await loaded(page);
      await page.getByRole('button', { name: 'Delete account' }).click();
      await expect(page.getByRole('dialog', { name: 'Delete your account?' })).toBeVisible();
      await page.evaluate(() => window.scrollTo(0, 0));
    },
  },
  '27': {
    reference: 'web/27-sign-in.html',
    dialog: true,
    run: async (page) => {
      await page.goto('/');
      await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
      await page.getByRole('link', { name: 'Sign in' }).click();
      await expect(page.getByRole('dialog', { name: 'Sign in' })).toBeVisible();
    },
  },
  '27b': {
    reference: 'web/27b-sign-in-email.html',
    dialog: true,
    run: async (page) => {
      await page.goto('/');
      await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
      await page.getByRole('link', { name: 'Sign in' }).click();
      await page.getByRole('button', { name: 'Use email' }).click();
      await page.locator('#email').fill('sample.reader@example.com');
      await page.locator('#password').fill('samplepassword');
      await page.locator('#password').blur();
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
};

for (const [name, { reference, dialog, run }] of Object.entries(flows)) {
  for (const size of SIZES) {
    test(`${name} looks like its screen at ${size.width} px`, async ({ page }, info) => {
      await page.setViewportSize(size);
      await run(page);
      await settled(page);
      await matchesReference(page, null, reference, `${name}-${size.width}`, info, !dialog);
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

test('Forgot password on the website sends the link (27b → 14g → 14h)', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('link', { name: 'Sign in' }).click();
  await page.getByRole('button', { name: 'Use email' }).click();
  await page.getByRole('link', { name: 'Forgot password?' }).click();
  await page.locator('#email').fill('sample.reader@example.com');
  await page.getByRole('button', { name: 'Send link' }).click();
  await expect(page.getByRole('dialog', { name: 'Check your email' })).toContainText('sample.reader@example.com');
});

test('28c: Get a new link opens Reset your password', async ({ page }) => {
  await page.goto('/new-password.html?mode=resetPassword&oobCode=old-code');
  await loaded(page);
  await page.getByRole('link', { name: 'Get a new link' }).click();
  await expect(page.getByRole('dialog', { name: 'Reset your password' })).toBeVisible();
});

test('Your votes rows open the post', async ({ page }) => {
  await signIn(page);
  await page.goto('/account.html');
  await loaded(page);
  await page.locator('.ct-needs__link').last().click();
  await expect(page).toHaveURL(/result\.html\?post=x%3A1845000000000000000/);
  await expect(page.locator('#verdict-title')).toBeVisible();
});
