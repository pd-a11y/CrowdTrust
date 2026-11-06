import { revealResult } from './reveal';

function panel(score: number) {
  const root = document.createElement('div');
  root.innerHTML = `<p class="ct-verdict__row"><span class="ct-verdict__num">${score}</span></p><div class="ct-reasons__grid"></div>`;
  document.body.replaceChildren(root);
  return root;
}

afterEach(() => {
  delete (window as { CT?: unknown }).CT;
});

test('without the package script the number is placed at once and the bars are marked for their reveal', () => {
  const root = panel(48);
  revealResult(root);
  expect(root.querySelector('.ct-verdict__num')?.textContent).toBe('48');
  expect(root.querySelector('.ct-reasons__grid')?.classList.contains('is-revealing')).toBe(true);
});

test('with reduced motion the number is placed at once', () => {
  (window as unknown as { CT: { reducedMotion(): boolean } }).CT = { reducedMotion: () => true };
  const root = panel(10);
  revealResult(root);
  expect(root.querySelector('.ct-verdict__num')?.textContent).toBe('10');
});

test('otherwise the number counts from 50 to the score over 600 ms', () => {
  (window as unknown as { CT: { reducedMotion(): boolean } }).CT = { reducedMotion: () => false };
  const frames: FrameRequestCallback[] = [];
  const raf = vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => (frames.push(cb), frames.length));
  const now = vi.spyOn(performance, 'now').mockReturnValue(1000);
  const root = panel(10);
  const num = root.querySelector('.ct-verdict__num')!;
  revealResult(root);
  expect(num.textContent).toBe('50');
  now.mockReturnValue(1300);
  frames.shift()!(1300);
  expect(Number(num.textContent)).toBeGreaterThan(10);
  expect(Number(num.textContent)).toBeLessThan(50);
  now.mockReturnValue(1700);
  frames.shift()!(1700);
  expect(num.textContent).toBe('10');
  expect(frames).toHaveLength(0);
  raf.mockRestore();
  now.mockRestore();
});
