// The result reveal: while the marker glides from 50 to the score (CT.glide, 600 ms), the number counts up from 50 with
// the same timing, and the reason bars draw out from the zero line (styles/fixes.css). It runs once, when a new result
// renders, never on a re-render after a vote or a thumb. With reduced motion the number and the bars are placed at once.

const DURATION = 600; // --ct-glide-duration
const FROM = 50;

/** Close to the glide's cubic-bezier(.25, .7, .35, 1): fast out, settling at the end. */
const ease = (t: number) => 1 - (1 - t) ** 3;

export function revealResult(root: ParentNode): void {
  root.querySelector('.ct-reasons__grid')?.classList.add('is-revealing');
  const num = root.querySelector<HTMLElement>('.ct-verdict__num');
  if (!num || !window.CT || window.CT.reducedMotion()) return;
  const target = Number(num.textContent);
  if (!Number.isFinite(target) || target === FROM) return;
  const start = performance.now();
  const tick = (now: number) => {
    if (!num.isConnected) return;
    const t = Math.min(1, (now - start) / DURATION);
    num.textContent = String(Math.round(FROM + (target - FROM) * ease(t)));
    if (t < 1) requestAnimationFrame(tick);
  };
  num.textContent = String(FROM);
  requestAnimationFrame(tick);
}
