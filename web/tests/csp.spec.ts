// The built website under its content security policy (system design 4.1.7, table 4.6), in the `csp` project. The
// test build (vite build --mode test into dist-test) is served by `vite preview` with the headers firebase.json gives
// the site's pages (vite.config.ts). That build talks to the mock and uses the fake sign-in: the policy here therefore
// allows the mock's origin, http://localhost:4010, in connect-src where the deployed policy allows the API's, and its
// sign-in domain is localhost. Google's own sign-in can only be tried on a preview channel (docs/setup/deployment.md).
// Any violation the page reports, or any console message about the policy, fails the test it happens in. Each page
// must also arrive with the policy: without the header, a walk with no violation would show nothing.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test as base, type Page } from '@playwright/test';
import { texts } from '../../shared/mock/fixtures';
import { fillPolicy, policyOf } from '../../shared/vite/hosting-policy.mjs';
import { ready } from './helpers';

/** firebase.json's policy as the preview server must send it: the mock's origin for the API's, localhost for the sign-in domain. */
const POLICY = fillPolicy(policyOf(readFileSync(resolve(import.meta.dirname, '../../firebase.json'), 'utf8')), 'http://localhost:4010', 'localhost');

const test = base.extend<{ violations: string[] }>({
  violations: [
    async ({ page }, use) => {
      const violations: string[] = [];
      // The page's own report of what the policy blocked, written to the console where the listener below reads it.
      await page.addInitScript(() =>
        document.addEventListener('securitypolicyviolation', (e) => console.error(`securitypolicyviolation: ${e.effectiveDirective} blocked ${e.blockedURI || 'inline'}`)),
      );
      page.on('console', (message) => {
        if (/securitypolicyviolation|Content Security Policy/i.test(message.text())) violations.push(message.text());
      });
      await use(violations);
      expect(violations).toEqual([]);
    },
    { auto: true },
  ],
});

const USER = JSON.stringify({ uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' });

/** Signed in with the fake sign-in, as the other tests are. */
async function signIn(page: Page) {
  await page.goto('/');
  await page.evaluate((u) => sessionStorage.setItem('ct:fake-user', u), USER);
}

/** The width an element is drawn at, in pixels. */
const width = (page: Page, selector: string) => page.locator(selector).first().evaluate((el) => el.getBoundingClientRect().width);

const PAGES = ['/', '/result.html?post=x%3A1845000000000000000', '/how-it-works.html', '/privacy.html', '/extension.html', '/account.html', '/needs-votes.html', '/new-password.html?mode=resetPassword&oobCode=sample-reset-code'];

for (const path of PAGES) {
  test(`${path} loads its scripts, styles and fonts under the policy`, async ({ page }) => {
    await signIn(page);
    const answer = await page.goto(path);
    expect(answer?.headers()['content-security-policy']).toBe(POLICY);
    expect(answer?.headers()['x-frame-options']).toBe('DENY');
    await ready(page);
    expect(page.url().endsWith(path)).toBe(true);
    await expect(page.locator('body')).toHaveCSS('font-family', /Fira Sans/);
    expect(await page.evaluate(async () => (await document.fonts.ready, [...document.fonts].some((font) => font.status === 'loaded')))).toBe(true);
  });
}

test('the home’s head script runs and its example replays', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/');
  // The head script's class is on while the example's bar fills; it is the inline script whose hash the policy holds.
  await page.waitForFunction(() => {
    const fill = document.querySelector('.ct-example__checking .ct-progress__fill');
    return document.documentElement.classList.contains('ct-replay') && !!fill && fill.getBoundingClientRect().width > 0;
  });
  await page.waitForFunction(() => !document.documentElement.classList.contains('ct-replay'), null, { timeout: 10000 });
  await expect(page.locator('.ct-example__stack > .ct-verdict')).toHaveCSS('opacity', '1');
});

test('a check runs to its result: the bar fills and the marker stands at the score', async ({ page }) => {
  // The bar is drawn every frame without reduced motion. The check's answer comes after 3 s, so the bar is seen
  // filling; a CORS preflight goes on to the mock at once.
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.route('**/checks', async (route) => {
    if (route.request().method() !== 'OPTIONS') await new Promise((done) => setTimeout(done, 3000));
    await route.continue();
  });
  await signIn(page);
  await page.goto('/');
  await ready(page);
  await page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' }).fill(`${texts.buses} Checked under the policy.`);
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.getByRole('heading', { name: 'Checking this post…' })).toBeVisible();
  await expect.poll(() => width(page, '.ct-hero .ct-progress__fill')).toBeGreaterThan(0);
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  // The score's position is a style attribute set by script (shared/src/ui/parts.ts): without it the marker sits at 50.
  const strip = page.locator('.ct-verdict .ct-strip').first();
  expect(await strip.evaluate((el) => getComputedStyle(el).getPropertyValue('--ct-score').trim())).toBe('54');
});

test('a result’s reasons are drawn with their bars, and How this score was built opens', async ({ page }) => {
  await page.goto('/result.html?post=x%3A1845000000000000000');
  await ready(page);
  // Each bar of What moved it from 50 has its width only from a style attribute set by script.
  await expect(page.locator('main .ct-reason__fill').first()).toBeVisible();
  expect(await width(page, 'main .ct-reason__fill')).toBeGreaterThan(0);
  await page.getByRole('link', { name: 'How this score was built' }).click();
  await expect(page.getByRole('dialog', { name: 'How this score was built' })).toBeVisible();
});

test('the fake sign-in and a vote complete', async ({ page }) => {
  await page.goto('/');
  await ready(page);
  await page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' }).fill(`${texts.buses} Voted on under the policy.`);
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
  await page.getByRole('button', { name: 'Real' }).click();
  await page.getByRole('button', { name: 'Continue with Google' }).click();
  await page.getByRole('button', { name: 'Agree and continue' }).click();
  await expect(page.locator('.ct-act')).toContainText('You voted Real.');
  await expect(page.getByRole('link', { name: 'Account' })).toBeVisible();
});
