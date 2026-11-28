// Which words mattered (UI Pass 7.9 and 7.9.1): what ends the Post text row on every details page (07d, 09f,
// 11d, 16d; 22e on the website), the four states of the section it opens (16e to 16h; 22i to 22l), and the client's
// side of the ask (UI package README, Using it in the extension). `js/ct.js` owns the button, its label, the section's
// open state and the asking state, and sends ct-words-ask from the section; the client asks
// GET /posts/{post_id}/explanation and puts the answer in the section, with the same parts the renderer draws.
import { ApiError } from '../api/errors';
import type { Explanation, ExplanationWord } from '../api/types';
import { barPercent, group, readyWords, type Direction } from '../model/words';
import { h, type Child } from './h';

/**
 * An open section: asking (16e, drawn at `elapsed` ms), the words (16f), no word details for this post (16g), the
 * service busy (16h) or too many requests in a short time (the rate-limited line that components.html shows).
 */
export type WordsState =
  | { kind: 'asking'; elapsed: number }
  | { kind: 'shown'; words: ExplanationWord[] }
  | { kind: 'unavailable' }
  | { kind: 'busy' }
  | { kind: 'rate_limited' };

/** The section's id, which the button names in aria-controls, as the details pages and 22e draw it. */
export const WORDS_ID = 'words';
/** The working line's id: it names the bar. */
const STATUS_ID = 'words-status';
/** The bar fills over the typical 10 s and holds at 90%; a placeholder until the request has been timed (README). */
const TYPICAL_MS = 10000;

const LABELS: Record<Direction, string> = { real: 'Reads more like true posts', fake: 'Reads more like false posts' };

const nowrap = (text: string) => h('span', { class: 'ct-nowrap' }, text);
/** The section's line: `role="status"`, so each line is announced when it appears. */
const line = (...text: Child[]) => h('p', { class: 'ct-words__status', role: 'status' }, ...text);
/** Try again is js/ct.js's: it puts the asking state back and asks again through ct-words-ask. */
const retry = () => h('button', { class: 'ct-link ct-words__retry', type: 'button' }, 'Try again');

/** The asking state: the line, which names the bar, and the bar with no hint and no Cancel. At rest (null) as the template holds it. */
function asking(elapsed: number | null): Node[] {
  const now = elapsed === null ? 0 : Math.round(Math.min(elapsed / TYPICAL_MS, 0.9) * 100);
  return [
    h('p', { class: 'ct-words__status', id: STATUS_ID, role: 'status' }, 'Working out which words mattered…'),
    h(
      'div',
      {
        class: 'ct-progress',
        role: 'progressbar',
        'aria-labelledby': STATUS_ID,
        'aria-valuemin': '0',
        'aria-valuemax': '100',
        'aria-valuenow': String(now),
        'data-ct-elapsed': elapsed === null ? null : String(elapsed),
        'data-ct-typical': elapsed === null ? null : String(TYPICAL_MS),
      },
      h('span', { class: 'ct-progress__fill', style: elapsed === null ? null : `width: ${now}%` }),
    ),
  ];
}

/** A group: its muted label, then an ordered list, largest first, a row for each word with its bar; none, and it is left out. */
function wordGroup(words: readonly ExplanationWord[], direction: Direction) {
  const list = group(words, direction);
  if (!list.length) return null;
  return h(
    'div',
    { class: 'ct-words__group' },
    h('p', { class: 'ct-words__label' }, LABELS[direction], h('span', { class: 'ct-sr' }, ', largest first')),
    h(
      'ol',
      { class: 'ct-words__list' },
      ...list.map((w) =>
        h('li', { class: 'ct-word' }, h('span', { class: 'ct-word__text' }, w.word), h('span', { class: 'ct-word__bar', 'aria-hidden': 'true' }, h('span', { class: 'ct-word__fill', style: `width: ${barPercent(w.weight)}%` }))),
      ),
    ),
  );
}

/** What an open section holds in each state (16e to 16h). */
export function wordsContent(state: WordsState): Node[] {
  switch (state.kind) {
    case 'asking':
      return asking(state.elapsed);
    case 'shown': {
      const groups = [wordGroup(state.words, 'real'), wordGroup(state.words, 'fake')].filter((g) => g !== null);
      if (!groups.length) return wordsContent({ kind: 'unavailable' });
      return [line(), ...groups, h('p', { class: 'ct-words__note' }, 'These show direction and relative size only. They don’t add up to the ', nowrap('points above.'))];
    }
    case 'unavailable':
      return [line('Word details aren’t available for ', nowrap('this post.'))];
    case 'busy':
      return [line('CrowdTrust is busy right now. Try again in ', nowrap('a moment.')), retry()];
    case 'rate_limited':
      return [line('Too many checks in a short time. Try again in ', nowrap('a minute.')), retry()];
  }
}

/**
 * What ends the Post text row: the button; its section, `hidden` and empty while closed (`state` null); and the
 * template with the asking state, which js/ct.js puts in the section each time it opens and on Try again.
 */
export function wordsParts(state: WordsState | null = null): Node[] {
  const open = state !== null;
  const template = h('template', { class: 'ct-words__asking' });
  // A template's children live in its content fragment, which ct.js clones; on the element itself it would clone nothing.
  template.content.append(...asking(null));
  return [
    h(
      'button',
      { class: 'ct-link ct-words__toggle', type: 'button', 'aria-expanded': String(open), 'aria-controls': WORDS_ID },
      h('span', { class: 'ct-words__ask', hidden: open }, 'Which words mattered'),
      h('span', { class: 'ct-words__hide', hidden: !open }, 'Hide words'),
    ),
    h('div', { class: 'ct-words', id: WORDS_ID, hidden: !open }, ...(state ? wordsContent(state) : [])),
    template,
  ];
}

/**
 * Puts a state in an open section, as the renderer draws it. Its line is announced when it appears (README,
 * Accessibility), and a status line that arrives with its text already in it is not: so, as js/ct.js does with the
 * working line, the line is emptied and filled again a frame later, and keeps its height meanwhile, so that Try again
 * and the rows under the section don't move. Once filled, the line is as the screen draws it, with no style left on it.
 */
function fill(section: HTMLElement, state: WordsState): void {
  section.replaceChildren(...wordsContent(state));
  const line = section.querySelector<HTMLElement>('.ct-words__status');
  if (!line?.firstChild) return;
  const kept = document.createDocumentFragment();
  line.style.minHeight = `${line.offsetHeight}px`;
  kept.append(...Array.from(line.childNodes));
  requestAnimationFrame(() => {
    line.append(kept);
    line.removeAttribute('style');
  });
}

/** An answer (table 4.5): `ready` gives its words (16f); `unavailable`, a status this version doesn't know, or no word it can show, 16g. */
export function wordsAnswer(answer: unknown): WordsState {
  const words = readyWords(answer);
  return words ? { kind: 'shown', words } : { kind: 'unavailable' };
}

/**
 * A failed ask: `service_unavailable` gives the busy line with Try again, `rate_limited` its own line with
 * Try again. A request that never reached the service gets the busy line, for the design has no line of its own for it
 * yet. A 404 and anything else give 16g's line. An ask that was called off shows nothing (null).
 */
export function wordsFailure(error: unknown): WordsState | null {
  const code = error instanceof ApiError ? error.code : null;
  if (code === 'aborted') return null;
  if (code === 'service_unavailable' || code === 'network') return { kind: 'busy' };
  if (code === 'rate_limited') return { kind: 'rate_limited' };
  return { kind: 'unavailable' };
}

/** Asks the service for the words of the post whose details hold the section; null when there is no post to ask about. */
export type AskWords = (signal: AbortSignal) => Promise<Explanation> | null;

/**
 * The client's side of Which words mattered. On each ct-words-ask from a section under `root`, ask, and put
 * the answer in that section only while it is still open and the answer belongs to the latest ask. The section is
 * filled in place, so focus and the button stay where they are, and its line is announced; js/ct.js stops the bar when
 * the answer takes its place.
 * Nothing is kept, so every opening asks again. After a 503 or a 429 with retry_after, an ask that comes before it has
 * passed (Try again, or opening the section again) waits out the rest before it asks (appendix B.4).
 */
export function answerWords(root: EventTarget, ask: AskWords): void {
  let latest = 0;
  let notBefore = 0;
  let running: AbortController | null = null;

  async function answer(section: HTMLElement): Promise<void> {
    const id = ++latest;
    running?.abort();
    const abort = new AbortController();
    running = abort;
    const current = () => id === latest && section.isConnected && !section.hidden;
    let state: WordsState | null = null;
    try {
      const wait = notBefore - Date.now();
      if (wait > 0) await pause(wait, abort.signal);
      const pending = current() ? ask(abort.signal) : null;
      if (pending) state = wordsAnswer(await pending);
    } catch (error) {
      const wait = error instanceof ApiError && (error.code === 'service_unavailable' || error.code === 'rate_limited') ? error.retryAfter : null;
      if (wait !== null && Number.isFinite(wait) && wait > 0) notBefore = Date.now() + wait * 1000;
      state = wordsFailure(error);
    } finally {
      if (running === abort) running = null;
    }
    if (state && current()) fill(section, state);
  }

  root.addEventListener('ct-words-ask', (e) => {
    const section = e.target;
    if (section instanceof HTMLElement && section.classList.contains('ct-words')) void answer(section);
  });
}

/** Waits out the rest of a retry_after before an ask; a later ask calls it off. */
function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener('abort', () => (clearTimeout(timer), reject(new ApiError(0, 'aborted'))), { once: true });
  });
}
