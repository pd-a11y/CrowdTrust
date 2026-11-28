import { expect, test } from '@playwright/test';

test.use({ viewport: { width: 360, height: 700 } });

const markerAt = (ms: number) => {
  const marker = document.querySelector<HTMLElement>('.ct-strip__marker')!;
  const strip = marker.closest<HTMLElement>('.ct-strip')!;
  const animation = marker.getAnimations()[0];
  if (!animation) return null;
  animation.pause();
  animation.currentTime = ms;
  const left = parseFloat(getComputedStyle(marker).left);
  return Math.round((left / strip.clientWidth) * 1000) / 10;
};

test('the marker glides past the score and back in 600 ms (16)', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/harness.html?state=16-voted');
  expect(await page.evaluate(markerAt, (0))).toBeCloseTo(50, 0);
  expect(await page.evaluate(markerAt, (240))).toBeCloseTo(52.8, 0);
  expect(await page.evaluate(markerAt, (432))).toBeCloseTo(53, 0);
  expect(await page.evaluate(() => document.querySelector('.ct-strip__marker')!.getAnimations()[0]!.effect!.getTiming().duration)).toBe(600);
});

test('with reduced motion the marker is placed at once', async ({ page }) => {
  await page.goto('/harness.html?state=16-voted');
  expect(await page.evaluate(() => document.querySelector('.ct-strip__marker')!.getAnimations().length)).toBe(0);
});

test('the progress hint appears at 3 s and Cancel at 20 s', async ({ page }) => {
  await page.clock.install();
  await page.goto('/harness.html?state=03-checking-first-seconds&live');
  const hint = page.locator('#checking-hint');
  await expect(hint).toHaveText('');
  await page.clock.runFor(3100);
  await expect(hint).toHaveText('Usually about 10 seconds');
  await expect(page.locator('#checking-cancel')).toBeHidden();
  await page.clock.runFor(17000);
  await expect(hint).toHaveText('Taking longer than usual');
  await expect(page.locator('#checking-cancel')).toBeVisible();
  await expect(page.locator('.ct-progress')).toHaveAttribute('aria-valuenow', '90');
});

// The home's example plays its check once (21; UI package README, Motion, The home): js/ct.js's replay(), in the page's
// own code, because the example arrives from the API after ct.js has loaded.
test.describe('the home’s example', () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  interface Mark {
    at: number;
    what: 'class' | 'cut' | 'width';
    value: string;
  }

  test('without reduced motion its bar fills over 2.2 s, then the result shows and its marker glides', async ({ page }) => {
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    // Every change of the html element's class and of the bar's width, with its time and what it shows then. The script
    // runs before the html element exists, so it watches the document.
    await page.addInitScript(() => {
      const marks: Mark[] = [];
      Object.assign(window, { marks });
      const shown = () => {
        const verdict = document.querySelector('.ct-example__stack > .ct-verdict');
        const checking = document.querySelector('.ct-example__checking');
        const marker = document.querySelector('.ct-example .ct-strip__marker');
        return [verdict && getComputedStyle(verdict).opacity, checking && getComputedStyle(checking).visibility, marker?.getAnimations().map((a) => a.effect?.getTiming().duration).join()].join(' ');
      };
      new MutationObserver((records) => {
        const at = performance.now();
        const root = document.documentElement;
        for (const r of records) {
          const el = r.target as HTMLElement;
          if (el === root && r.attributeName === 'class') marks.push({ at, what: root.classList.contains('ct-replay') ? 'class' : 'cut', value: shown() });
          else if (el.classList?.contains('ct-progress__fill') && el.closest('.ct-example__checking')) marks.push({ at, what: 'width', value: `${el.style.width} ${shown()}` });
        }
      }).observe(document, { attributes: true, subtree: true, attributeFilter: ['class', 'style'] });
    });
    await page.goto('/');
    await page.waitForFunction(() => (window as unknown as { marks: Mark[] }).marks.some((m) => m.what === 'cut'), null, { timeout: 10000 });
    const marks = await page.evaluate(() => (window as unknown as { marks: Mark[] }).marks);
    // The head script asked for it before the first paint.
    expect(marks[0]?.what).toBe('class');
    const widths = marks.filter((m) => m.what === 'width');
    const start = widths[0]!;
    // While it plays: Checking this post… shows over the bar, and the result is there but invisible.
    expect(start.value).toMatch(/ 0 visible $/);
    const at = (ms: number) => widths.reduce((best, m) => (Math.abs(m.at - start.at - ms) < Math.abs(best.at - start.at - ms) ? m : best));
    expect(parseFloat(at(1100).value)).toBeCloseTo((1100 / 2400) * 100, -1);
    // It holds at 90% and is filled at 2.2 s, as a 2.4 s check would be.
    const full = widths.find((m) => m.value.startsWith('100%'))!;
    expect(full.at - start.at).toBeGreaterThan(2100);
    expect(full.at - start.at).toBeLessThan(2400);
    expect(Math.max(...widths.filter((m) => m !== full).map((m) => parseFloat(m.value)))).toBeLessThanOrEqual(90);
    // The cut at 2.4 s: the result shows, Checking this post… is hidden again, and the marker glides for 600 ms.
    const cut = marks.find((m) => m.what === 'cut')!;
    expect(cut.at - start.at).toBeGreaterThan(2300);
    expect(cut.at - start.at).toBeLessThan(2600);
    expect(cut.value).toBe('1 hidden 600');
    // Once: it doesn't play again.
    await page.waitForTimeout(3000);
    expect(await page.evaluate(() => (window as unknown as { marks: Mark[] }).marks.filter((m) => m.what !== 'width').length)).toBe(2);
    expect(await page.evaluate(() => document.documentElement.hasAttribute('data-ct-replay-on'))).toBe(true);
  });

  test('with reduced motion it is simply the result, with its marker in place', async ({ page }) => {
    await page.goto('/');
    await expect(page.locator('.ct-example .ct-verdict')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.classList.contains('ct-replay'))).toBe(false);
    await expect(page.locator('.ct-example__stack > .ct-verdict')).toHaveCSS('opacity', '1');
    await expect(page.locator('.ct-example__checking')).toHaveCSS('visibility', 'hidden');
    expect(await page.locator('.ct-example .ct-strip__marker').evaluate((m) => m.getAnimations().length)).toBe(0);
    await expect(page.locator('.ct-example .ct-strip')).toHaveAttribute('style', /--ct-score: 51/);
  });
});
