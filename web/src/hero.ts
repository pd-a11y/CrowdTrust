// The home's box (21) and what it shows under it (21b; on the website also 01b, 01c, 04 to 04d and 20 to 20e), and the
// check itself, which runs on the home (21c): Checking this post… and the bar take the place of the box and Check inside
// the card, which keeps the box, its note and Check, invisible and inert, so it keeps its height. The hints come at 3 and
// 20 s, with Cancel, which returns to the box with its text; so does a check that gives no result, with its message
// under the box. A result opens the result page.
import type { Api } from '@shared/api/client';
import { ApiError } from '@shared/api/errors';
import type { CheckRequest, Result } from '@shared/api/types';
import { MAX_TEXT, toRequest } from '@shared/model/input';
import { drawable } from '@shared/model/known';
import { checkAlert } from '@shared/panel/controller';
import { h } from '@shared/ui/h';
import { icon } from '@shared/ui/icons';
import { progressBlock } from '@shared/ui/parts';
import { alertMessage, unreadableMessage, type HomeMessage } from './view';

/** The bar fills over the typical 10 s until the service says how long its checks take (progress.typical_seconds). */
const TYPICAL_MS = 10000;
/** The box is described by the line under it and by the keys line (21). */
const DESCRIBED_BY = 'paste-note paste-keys';

export interface HeroOptions {
  form: HTMLFormElement;
  api: Pick<Api, 'check'>;
  /** A result this version can draw: the result page shows it. */
  onResult(result: Result): void;
  /** Runs `draw` at once, or when the dialog open over the page (27 to 27g) has closed: how the answer of a check is drawn. */
  whenClear(draw: () => void): void;
  /** The page leaves 21, for a message under the box or a check: the example comes to rest. */
  onLeave(): void;
}

export class Hero {
  readonly box: HTMLTextAreaElement;
  /** 21c's card, while a check runs. */
  private card: HTMLElement | null = null;
  private abort: AbortController | null = null;
  private progress: CtProgress | null = null;
  private started = 0;
  private typical = TYPICAL_MS;

  constructor(private readonly o: HeroOptions) {
    this.box = o.form.querySelector<HTMLTextAreaElement>('#paste')!;
    // Editing the box clears the message about it. Enter in the box is js/ct.js's: it submits the form, as Check does.
    this.box.addEventListener('input', () => this.clear());
    o.form.addEventListener('submit', (e) => {
      e.preventDefault();
      this.submit();
    });
  }

  get checking(): boolean {
    return this.card !== null;
  }

  /** Check, or Enter in the box. The box is checked before anything is sent (01b, 01c), and focus stays in it. */
  submit(): void {
    const text = this.box.value;
    const request = toRequest(text);
    if (!request || (request.text !== undefined && request.text.length > MAX_TEXT)) {
      this.show(alertMessage(request ? 'too_long' : 'empty', text));
      this.box.focus();
      return;
    }
    void this.check(request, text);
  }

  /** A message under the box, which keeps its text; one about what is in the box marks it invalid, as 21b does. */
  show(message: HomeMessage): void {
    this.clear();
    this.o.onLeave();
    if (message.invalid) {
      this.box.setAttribute('aria-invalid', 'true');
      this.box.setAttribute('aria-describedby', `paste-error ${DESCRIBED_BY}`);
    }
    const alert = h(
      'p',
      { class: 'ct-alert', id: message.invalid ? 'paste-error' : null, role: 'alert' },
      icon('info-fill'),
      h('span', null, h('span', { class: 'ct-status__key' }, message.key), ` ${message.rest}`),
    );
    this.o.form.querySelector('button[type="submit"]')?.before(alert);
  }

  /** Cancel (after 20 s): the request is dropped and the box comes back as it was, with its text. */
  cancel(): void {
    const running = this.abort;
    this.abort = null;
    running?.abort();
    this.leave(null);
  }

  private clear(): void {
    this.box.removeAttribute('aria-invalid');
    this.box.setAttribute('aria-describedby', DESCRIBED_BY);
    this.o.form.querySelector('.ct-alert')?.remove();
  }

  /** 21c. A result opens the result page; anything else returns to the box (system design, table 4.5). */
  private async check(request: CheckRequest, text: string): Promise<void> {
    this.clear();
    this.o.onLeave();
    const abort = (this.abort = new AbortController());
    this.enter();
    try {
      const { result } = await this.o.api.check(request, {
        signal: abort.signal,
        onProgress: (p) => p.typical_seconds && this.retime(p.typical_seconds * 1000),
      });
      if (this.abort !== abort) return;
      this.progress?.finish();
      // A result this version can't draw (an unknown band, basis or gate status) is an answer it can't show (20e).
      this.answer(abort, () => (drawable(result) ? this.o.onResult(result) : this.leave(alertMessage('unknown', text))));
    } catch (e) {
      this.answer(abort, () => this.leave(this.messageFor(e, text)));
    }
  }

  /**
   * Draws what a check gave, as long as it is the check the reader waits for. With a dialog open over the page it waits
   * until that has closed: the result page would take it away, with what was typed in it.
   */
  private answer(abort: AbortController, draw: () => void): void {
    if (this.abort !== abort) return;
    this.o.whenClear(() => {
      if (this.abort === abort) draw();
    });
  }

  /** Cancel gives the box with its text; a link that can't be read, 21b's message by its reason; the rest, 20 to 20e. */
  private messageFor(e: unknown, text: string): HomeMessage | null {
    const error = e instanceof ApiError ? e : new ApiError(0, 'unknown');
    if (error.code === 'aborted') return null;
    if (error.code === 'post_unreadable') return unreadableMessage(error.reason);
    return alertMessage(checkAlert(error.code), text);
  }

  /** The card of 21c: the box, its note and Check kept in it, invisible and inert; Checking this post… and the bar over them. */
  private enter(): void {
    const form = this.o.form;
    const kept = h('div', { class: 'ct-hero__kept', 'aria-hidden': 'true', inert: true }, ...Array.from(form.childNodes));
    const block = progressBlock(0, TYPICAL_MS, () => this.cancel(), 'h2');
    this.card = h('div', { class: 'ct-hero__card ct-hero__card--checking' }, kept, block);
    form.replaceWith(this.card);
    this.started = Date.now();
    this.typical = TYPICAL_MS;
    this.progress = window.CT.progress(block.querySelector('.ct-progress'), { typical: TYPICAL_MS, elapsed: 0 });
  }

  /** The service says how long its checks take: the bar goes on from where it is, over that time. */
  private retime(typical: number): void {
    const bar = this.card?.querySelector('.ct-progress');
    if (!bar || typical === this.typical) return;
    this.typical = typical;
    this.progress?.stop();
    bar.setAttribute('data-ct-typical', String(typical));
    this.progress = window.CT.progress(bar, { typical, elapsed: Date.now() - this.started });
  }

  /** Back to the box as it was, with its text, and the message under it if there is one; focus goes to the box. */
  private leave(message: HomeMessage | null): void {
    this.abort = null;
    this.progress?.stop();
    this.progress = null;
    const card = this.card;
    if (!card) return;
    this.card = null;
    const kept = card.querySelector('.ct-hero__kept');
    if (kept) this.o.form.append(...Array.from(kept.childNodes));
    card.replaceWith(this.o.form);
    if (message) this.show(message);
    this.box.focus();
  }
}
