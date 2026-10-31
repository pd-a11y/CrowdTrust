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
