// The home's Example result: Sample B's card, which plays its check once (21; UI package README, Motion, The home), and
// is at rest under a message, a check or a dialog (21b, 21c, 27 to 27g). js/ct.js plays only the boxes, and glides only
// the strips, that are in the page when it loads; the example arrives later, from the API, so ct.js's replay() and
// glideInView() are reproduced here with CT.progress and CT.glide, honouring the head script's class ct-replay and the
// attribute data-ct-replay-on as ct.js does.
import type { Result } from '@shared/api/types';
import { h } from '@shared/ui/h';
import { draftOf, verdict } from '@shared/ui/parts';
import { webPostHeader } from './view';

/** ct.js's REPLAY: the bar fills as a 2.4 s check would, completes at 2.2 s, and at 2.4 s the result is there. */
const REPLAY = { typical: 2400, done: 2200, cut: 2400 };

export class Example {
  private stack: HTMLElement | null = null;
  private strip: HTMLElement | null = null;
  private glided = false;
  /** Observers and timers to cancel when the example comes to rest. */
  private pending: (() => void)[] = [];

  /** `atRest`: the page opens at a later moment (a message under the box, or a check), so the example doesn't play. */
  constructor(
    private readonly el: Element,
    private atRest = false,
  ) {}

  /** The result as 21 draws it, which then plays its check once, or as 21b, 21c and the dialogs draw it, at rest. */
  show(result: Result, onTry: () => void): void {
    const card = verdict(result, null, 'h3');
    this.strip = card.querySelector('.ct-strip');
    this.stack = this.atRest
      ? null
      : h(
          'div',
          { class: 'ct-example__stack', 'data-ct-replay': true },
          card,
          h('div', { class: 'ct-example__checking', 'aria-hidden': 'true' }, h('p', { class: 'ct-message__title' }, 'Checking this post…'), h('div', { class: 'ct-progress' }, h('span', { class: 'ct-progress__fill', style: 'width: 0%' }))),
        );
    this.el.replaceChildren(
      webPostHeader(draftOf(result.post), false),
      h('div', { class: 'ct-example__result' }, this.stack ?? card, h('button', { class: 'ct-button', type: 'button', onclick: onTry }, 'Try this example')),
    );
    this.el.closest('section')?.removeAttribute('hidden');
    if (this.stack) this.replay(this.stack);
    else this.rested();
  }

  /**
   * The page has left 21: a message under the box, a check, a dialog over the page. The example is drawn at rest, as 21b,
   * 21c and 27 to 27g draw it: the result alone, its strip gliding when it comes into view, if it hasn't glided yet. A
   * replay still playing stops at the cut.
   */
  rest(): void {
    if (this.atRest) return;
    this.atRest = true;
    const stack = this.stack;
    const card = stack?.querySelector('.ct-verdict');
    if (!stack || !card) return;
    this.pending.splice(0).forEach((cancel) => cancel());
    this.stack = null;
    stack.replaceWith(card);
    this.rested();
  }

  private rested(): void {
    document.documentElement.classList.remove('ct-replay');
    this.strip?.setAttribute('data-ct-glide', 'view');
    if (!this.glided) this.glideInView();
  }

  private glide(): void {
    this.glided = true;
    window.CT.glide(this.strip);
  }

  /** ct.js's glideInView(): once, when 60% of the strip shows; at once with reduced motion, which places the marker. */
  private glideInView(): void {
    const strip = this.strip;
    if (!strip || !('IntersectionObserver' in window) || window.CT.reducedMotion()) return this.glide();
    const io = new IntersectionObserver(
      (entries) => {
        if (!entries.some((e) => e.isIntersecting)) return;
        io.disconnect();
        this.glide();
      },
      { threshold: 0.6 },
    );
    io.observe(strip);
    this.pending.push(() => io.disconnect());
  }

  /**
   * ct.js's replay(): the page asked for it before its first paint (class ct-replay, unless reduced motion is on), and
   * data-ct-replay-on tells the head script that the replay has taken over. It starts when half of the line Checking
   * this post… is in view; without the class, with reduced motion or without IntersectionObserver the result is simply
   * there, and its marker glides when it comes into view.
   */
  private replay(box: HTMLElement): void {
    const root = document.documentElement;
    const bar = box.querySelector('.ct-progress');
    root.setAttribute('data-ct-replay-on', '');
    if (!bar || !root.classList.contains('ct-replay') || window.CT.reducedMotion() || !('IntersectionObserver' in window)) {
      root.classList.remove('ct-replay');
      return this.glideInView();
    }
    const io = new IntersectionObserver(
      (entries) => {
        if (!entries.some((e) => e.isIntersecting)) return;
        io.disconnect();
        const run = window.CT.progress(bar, { typical: REPLAY.typical, elapsed: 0 });
        const done = setTimeout(() => run?.finish(), REPLAY.done);
        // The cut: the result shows, Checking this post… is hidden again, and the marker glides from 50.
        const cut = setTimeout(() => {
          root.classList.remove('ct-replay');
          this.glide();
        }, REPLAY.cut);
        this.pending.push(() => {
          run?.stop();
          clearTimeout(done);
          clearTimeout(cut);
        });
      },
      { threshold: 0.5 },
    );
    io.observe(bar.previousElementSibling ?? bar);
    this.pending.push(() => io.disconnect());
  }
}
