// The result page (22, 22c to 22l): Report a problem, How this score was built and Score history as dialogs over the page,
// a long text with Show all, and Which words mattered inside the first dialog. Dialogs are drawn in the window, as 26b and 27
// are. page.route plays the service's answers about the words, so no test changes the mock's scenario under another.
import { readFileSync } from 'node:fs';
import { expect, test, type Page, type Route } from '@playwright/test';
import { texts } from '../../shared/mock/fixtures';
import { axe, home, matchesReference, overflowX, settled, uiDir } from './helpers';

const SIZES = [
  { width: 1280, height: 800 },
  { width: 390, height: 844 },
];

/** The long text of 22g and 22h: the first four paragraphs of 01c's article. */
const LONG = /id="post-text">([^<]*)</.exec(readFileSync(`${uiDir}/screens/web/22g-long-text.html`, 'utf8'))![1]!;

const box = (page: Page) => page.getByRole('textbox', { name: 'Paste a link to a post, or the text itself' });

/** The home, then a pasted text checked there: the result page opens with the result. */
async function check(page: Page, text: string = texts.buses) {
  await home(page);
  await box(page).fill(text);
  await page.getByRole('button', { name: 'Check' }).click();
  await expect(page.locator('#verdict-title')).toHaveText('Trust Index 54 out of 100: Uncertain');
}

const blur = (page: Page) => page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
const dialog = (page: Page, name: string) => page.getByRole('dialog', { name });

/** 22e: How this score was built, at rest. */
async function built(page: Page) {
  await check(page);
  await page.getByRole('link', { name: 'How this score was built' }).click();
  await expect(dialog(page, 'How this score was built')).toBeVisible();
}

/** The words section's request answers with `status` and `body`; a CORS preflight goes on to the mock. */
const explain = (page: Page, handle: (route: Route) => unknown) => page.route('**/explanation', (route) => (route.request().method() === 'OPTIONS' ? route.continue() : handle(route)));
const reply = (status: number, body: unknown) => (route: Route) =>
  route.fulfill({ status, headers: { 'Access-Control-Allow-Origin': '*' }, contentType: 'application/json', body: JSON.stringify(body) });
const apiError = (code: string, retry_after: number | null) => ({ code, message: `Test: ${code}.`, reason: null, retry_after });
const hold = (page: Page) => explain(page, () => {});

const askWords = (page: Page) => dialog(page, 'How this score was built').getByRole('button', { name: 'Which words mattered' }).click();

/** 22i is drawn 4 s into the ask: the request is held, and the clock is fixed 4 s after the section opened. */
async function working(page: Page) {
  const start = new Date('2026-10-13T10:00:00+08:00');
  await hold(page);
  await built(page);
  await blur(page);
  await page.clock.setFixedTime(start);
  await askWords(page);
  await expect(page.getByRole('progressbar')).toBeVisible();
  await page.clock.setFixedTime(new Date(start.getTime() + 4000));
  await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '40');
  await page.mouse.move(0, 0);
  await blur(page);
}

async function words(page: Page) {
  await built(page);
  await askWords(page);
  await expect(page.locator('#words .ct-word__text').first()).toHaveText('council');
  await page.mouse.move(0, 0);
  await blur(page);
}

async function unavailable(page: Page) {
  await explain(page, reply(200, { status: 'unavailable', words: [], model_version: 'test', text_sha256: 'x' }));
  await built(page);
  await askWords(page);
  await expect(page.locator('#words')).toContainText('Word details aren’t available for this post.');
  await page.mouse.move(0, 0);
  await blur(page);
}

async function busy(page: Page) {
  await explain(page, reply(503, apiError('service_unavailable', 2)));
  await built(page);
  await askWords(page);
  await expect(page.locator('#words')).toContainText('CrowdTrust is busy right now. Try again in a moment.');
  await page.mouse.move(0, 0);
  await blur(page);
}

const flows: Record<string, { reference: string; dialog: boolean; run: (page: Page) => Promise<void> }> = {
  '22c': {
    reference: 'web/22c-report-a-problem.html',
    dialog: true,
    run: async (page) => {
      await check(page);
      await page.getByRole('link', { name: 'Report a problem' }).click();
      await expect(dialog(page, 'Report a problem')).toBeVisible();
      await blur(page);
    },
  },
  '22d': {
    reference: 'web/22d-report-sent.html',
    dialog: true,
    run: async (page) => {
      await check(page);
      await page.getByRole('link', { name: 'Report a problem' }).click();
      await dialog(page, 'Report a problem').getByRole('button', { name: 'Send report' }).click();
      await expect(dialog(page, 'Report sent')).toBeVisible();
      await blur(page);
    },
  },
  '22e': { reference: 'web/22e-how-this-score-was-built.html', dialog: true, run: async (page) => (await built(page), await blur(page)) },
  '22f': {
    reference: 'web/22f-score-history.html',
    dialog: true,
    run: async (page) => {
      await check(page);
      await page.getByRole('link', { name: 'Score history' }).click();
      await expect(dialog(page, 'Score history')).toBeVisible();
      await blur(page);
    },
  },
  '22g': {
    reference: 'web/22g-long-text.html',
    dialog: false,
    run: async (page) => {
      await check(page, LONG);
      await expect(page.getByRole('button', { name: 'Show all' })).toBeVisible();
    },
  },
  '22h': {
    reference: 'web/22h-long-text-shown.html',
    dialog: false,
    run: async (page) => {
      await check(page, LONG);
      await page.getByRole('button', { name: 'Show all' }).click();
      await expect(page.getByRole('button', { name: 'Show less' })).toBeVisible();
      await page.mouse.move(0, 0);
    },
  },
  '22i': { reference: 'web/22i-working-out-the-words.html', dialog: true, run: working },
  '22j': { reference: 'web/22j-words-shown.html', dialog: true, run: words },
  '22k': { reference: 'web/22k-words-not-available.html', dialog: true, run: unavailable },
  '22l': { reference: 'web/22l-words-service-busy.html', dialog: true, run: busy },
};

for (const [name, { reference, dialog: inWindow, run }] of Object.entries(flows)) {
  for (const size of SIZES) {
    test(`${name} looks like its screen at ${size.width} px`, async ({ page }, info) => {
      await page.setViewportSize(size);
      await run(page);
      await settled(page);
      await matchesReference(page, null, reference, `${name}-${size.width}`, info, !inWindow);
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

// ---- Dialogs: focus goes in and stays in; Close and Escape close, and focus returns to the link. A click on the scrim
// closes the two that only show (22e, 22f); Report a problem is a form (22c), which a stray click leaves open.

const dialogs = [
  { name: 'How this score was built', link: 'How this score was built', scrim: true },
  { name: 'Score history', link: 'Score history', scrim: true },
  { name: 'Report a problem', link: 'Report a problem', scrim: false },
] as const;

for (const { name, link, scrim } of dialogs) {
  test.describe(`${name} as a dialog`, () => {
    test.beforeEach(async ({ page }) => {
      await page.setViewportSize(SIZES[0]!);
      await check(page);
      await page.getByRole('link', { name: link }).click();
      await expect(dialog(page, name)).toBeVisible();
    });

    test('moves focus inside, and keeps it there', async ({ page }) => {
      const inside = () => page.evaluate(() => !!document.activeElement?.closest('dialog.ct-sheet'));
      expect(await inside()).toBe(true);
      const count = await dialog(page, name).evaluate((d) => d.querySelectorAll('a[href], button:not([hidden]), input, textarea').length);
      for (let i = 0; i < count + 2; i++) {
        await page.keyboard.press('Tab');
        expect(await inside()).toBe(true);
      }
      for (let i = 0; i < count + 2; i++) {
        await page.keyboard.press('Shift+Tab');
        expect(await inside()).toBe(true);
      }
    });

    const ways: [string, (page: Page) => Promise<unknown>][] = [
      ['Close', (page) => dialog(page, name).getByRole('button', { name: 'Close' }).click()],
      ['Escape', (page) => page.keyboard.press('Escape')],
    ];
    // The scrim is the window outside the dialog.
    if (scrim) ways.push(['a click on the scrim', (page) => page.mouse.click(5, 5)]);
    for (const [how, close] of ways) {
      test(`closes with ${how}, and focus returns to ${link}`, async ({ page }) => {
        await close(page);
        await expect(page.getByRole('dialog')).toHaveCount(0);
        await expect(page.getByRole('link', { name: link })).toBeFocused();
      });
    }

    if (!scrim) {
      test('a click on the scrim leaves it open', async ({ page }) => {
        await page.mouse.click(5, 5);
        await expect(dialog(page, name)).toBeVisible();
      });
    }

    if (scrim) {
      test('a press inside the dialog that ends on the scrim leaves it open', async ({ page }) => {
        const title = await dialog(page, name).locator('.ct-sheet__title').boundingBox();
        await page.mouse.move(title!.x + 4, title!.y + 4);
        await page.mouse.down();
        await page.mouse.move(5, 5);
        await page.mouse.up();
        await expect(dialog(page, name)).toBeVisible();
      });
    }

    test('a click inside the dialog leaves it open', async ({ page }) => {
      await dialog(page, name).locator('.ct-sheet__title').click();
      await expect(dialog(page, name)).toBeVisible();
    });
  });
}

test('Score history’s How it works opens The record on Ethereum', async ({ page }) => {
  await check(page);
  await page.getByRole('link', { name: 'Score history' }).click();
  await dialog(page, 'Score history').getByRole('link', { name: 'How it works' }).click();
  await expect(page).toHaveURL(/how-it-works\.html#record$/);
  await expect(page.getByRole('heading', { name: 'The record on Ethereum' })).toBeVisible();
});

// ---- A long text: Show all and Show less.

test('a short text is whole, with no Show all (22)', async ({ page }) => {
  await check(page);
  await expect(page.locator('.ct-post__more')).toBeHidden();
  await expect(page.locator('#post-text')).not.toHaveClass(/is-cut/);
});

test('Show all shows the whole text and Show less cuts it again, with the button in view (22g, 22h)', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 600 });
  await check(page, LONG);
  const text = page.locator('#post-text');
  const more = page.locator('.ct-post__more');
  const height = async () => (await text.boundingBox())!.height;
  await expect(more).toHaveText('Show all');
  await expect(more).toHaveAttribute('aria-expanded', 'false');
  await expect(more).toHaveAttribute('aria-controls', 'post-text');
  const cut = await height();
  await more.click();
  await expect(more).toHaveText('Show less');
  await expect(more).toHaveAttribute('aria-expanded', 'true');
  await expect(more).toBeFocused();
  expect(await height()).toBeGreaterThan(cut * 2);
  await more.evaluate((b) => b.scrollIntoView({ block: 'center' }));
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await more.click();
  await expect(more).toHaveText('Show all');
  expect(await height()).toBe(cut);
  await expect(more).toBeInViewport();
  // All of the text stays in the page for a screen reader, cut or not.
  await expect(text).toHaveText(LONG);
});

test('the text is counted again when the window changes (22g)', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await check(page, LONG);
  const more = page.locator('.ct-post__more');
  await expect(more).toBeVisible();
  await page.setViewportSize({ width: 360, height: 800 });
  await expect(more).toBeVisible();
  // A text of twelve lines or more is cut; at 1280 px the same words fit in fewer than twelve.
  await page.setViewportSize({ width: 1920, height: 1000 });
  await settled(page);
  const lines = await page.locator('#post-text').evaluate((t) => Math.round(t.scrollHeight / parseFloat(getComputedStyle(t).lineHeight)));
  expect(await more.isVisible()).toBe(lines > 11);
});

// ---- Which words mattered, inside the dialog (22i to 22l).

test.describe('Which words mattered', () => {
  test.beforeEach(async ({ page }) => {
    await page.setViewportSize(SIZES[0]!);
  });

  const toggle = (page: Page) => dialog(page, 'How this score was built').locator('.ct-words__toggle');

  test('the button asks for the post’s words and shows them in two groups (22j)', async ({ page }) => {
    const asks: string[] = [];
    page.on('request', (r) => r.method() === 'GET' && r.url().endsWith('/explanation') && asks.push(decodeURIComponent(r.url())));
    await built(page);
    await expect(toggle(page)).toHaveAccessibleName('Which words mattered');
    await expect(toggle(page)).toHaveAttribute('aria-expanded', 'false');
    await askWords(page);
    await expect(toggle(page)).toHaveAccessibleName('Hide words');
    await expect(toggle(page)).toHaveAttribute('aria-expanded', 'true');
    await expect(page.locator('#words .ct-words__label')).toHaveText(['Reads more like true posts, largest first', 'Reads more like false posts, largest first']);
    await expect(page.locator('#words .ct-word__text')).toHaveText(['council', 'confirmed', 'today', 'all', 'free']);
    await expect(toggle(page)).toBeFocused();
    expect(asks).toHaveLength(1);
    expect(asks[0]).toMatch(/\/posts\/text:[0-9a-f]{64}\/explanation$/);
  });

  test('Hide words closes the section, and opening it again asks again (22i)', async ({ page }) => {
    const asks: string[] = [];
    page.on('request', (r) => r.method() === 'GET' && r.url().endsWith('/explanation') && asks.push(r.url()));
    await built(page);
    await askWords(page);
    await expect(page.locator('#words .ct-word__text').first()).toHaveText('council');
    await toggle(page).click();
    await expect(page.locator('#words')).toBeHidden();
    await expect(toggle(page)).toHaveAccessibleName('Which words mattered');
    await page.unroute('**/explanation');
    await hold(page);
    await toggle(page).click();
    await expect(page.locator('#words .ct-words__status')).toHaveText('Working out which words mattered…');
    await expect(page.getByRole('progressbar')).toBeVisible();
    await expect.poll(() => asks.length).toBe(2);
    // A held answer that arrives after the section was closed is dropped.
    await toggle(page).click();
    await expect(page.locator('#words')).toBeHidden();
  });

  test('a busy service gives the line with Try again, and Try again asks again (22l)', async ({ page }) => {
    let asks = 0;
    await explain(page, (route) => {
      asks += 1;
      return asks === 1 ? reply(503, apiError('service_unavailable', 1))(route) : route.continue();
    });
    await built(page);
    await askWords(page);
    await expect(page.locator('#words .ct-words__status')).toHaveText('CrowdTrust is busy right now. Try again in a moment.');
    await dialog(page, 'How this score was built').getByRole('button', { name: 'Try again' }).click();
    await expect(page.locator('#words .ct-word__text').first()).toHaveText('council');
    expect(asks).toBe(2);
    await expect(toggle(page)).toBeFocused();
  });

  test('too many requests give their own line with Try again', async ({ page }) => {
    await explain(page, reply(429, apiError('rate_limited', 1)));
    await built(page);
    await askWords(page);
    await expect(page.locator('#words .ct-words__status')).toHaveText('Too many checks in a short time. Try again in a minute.');
    await expect(dialog(page, 'How this score was built').getByRole('button', { name: 'Try again' })).toBeVisible();
  });

  test('a request that never reaches the service gives the busy line', async ({ page }) => {
    await explain(page, (route) => route.abort());
    await built(page);
    await askWords(page);
    await expect(page.locator('#words .ct-words__status')).toHaveText('CrowdTrust is busy right now. Try again in a moment.');
  });

  test('a post with no word details, or one the service doesn’t know, gives the not-available line (22k)', async ({ page }) => {
    await explain(page, reply(404, apiError('not_found', null)));
    await built(page);
    await askWords(page);
    await expect(page.locator('#words .ct-words__status')).toHaveText('Word details aren’t available for this post.');
    await expect(dialog(page, 'How this score was built').getByRole('button', { name: 'Try again' })).toHaveCount(0);
  });

  test('closing the dialog while the service is asked leaves nothing behind', async ({ page }) => {
    await hold(page);
    await built(page);
    await askWords(page);
    await expect(page.getByRole('progressbar')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByRole('progressbar')).toHaveCount(0);
    await page.getByRole('link', { name: 'How this score was built' }).click();
    await expect(toggle(page)).toHaveAccessibleName('Which words mattered');
    await expect(page.locator('#words')).toBeHidden();
  });
});
