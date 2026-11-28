// Which words mattered in the side panel, with the package's js/ct.js doing its part: the button,
// its label, the section's open state, the asking state and the event ct-words-ask. The controller asks and fills the
// section in place, so each answer is compared with the screen that draws it.
import '@ui/js/ct.js';
import * as f from '../../mock/fixtures.ts';
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { Explanation } from '../api/types';
import { applyFixes, lines, screen } from '../test/parity';
import { links, states } from '../test/states';
import { Panel } from './controller';
import type { View } from './view';

interface Ask {
  id: string;
  signal: AbortSignal;
  resolve(answer: Explanation): void;
  reject(error: unknown): void;
}

function setup(initial: View = states['16d-how-this-score-was-built']!) {
  const asks: Ask[] = [];
  const api = {
    explanation: (id: string, o: { signal: AbortSignal }) => new Promise<Explanation>((resolve, reject) => asks.push({ id, signal: o.signal, resolve, reject })),
    getHistory: async () => f.history.b13,
  } as unknown as Api;
  const root = document.createElement('div');
  document.body.replaceChildren(root);
  const panel = new Panel(root, { api, links, initial });
  return { panel, root, asks };
}

const explanation = (words: unknown = f.words.b, status: unknown = 'ready') =>
  ({ status, words, model_version: '4i4o-2026-10', text_sha256: '8ded1465c12100db2b83f79d4ba9920a67b0d6eedc6f6756aa5bc763de73fb1f' }) as Explanation;

const toggle = (root: Element) => root.querySelector<HTMLButtonElement>('.ct-words__toggle')!;
const section = (root: Element) => root.querySelector<HTMLElement>('#words')!;
const retry = (root: Element) => root.querySelector<HTMLButtonElement>('.ct-words__retry')!;
const settle = () => new Promise((r) => setTimeout(r, 0));
const frame = () => new Promise((r) => requestAnimationFrame(r));
/** One frame, under fake timers. */
const FRAME = 16;
/** The answer is in: the section at once, and its line a frame later, so that it is announced. */
const answered = async () => {
  await settle();
  await frame();
};
/** The page as it stands, and as a screen file draws it, after the documented fixes. */
const page = (root: Element) => lines(root.querySelector('.ct-panel')!);
const drawn = (name: string) => lines(applyFixes(screen(`panel/${name}.html`)).querySelector('.ct-panel')!);
/** What the section holds, and what components.html shows for the rate-limited line, which no screen draws. */
const held = (el: Element) => Array.from(el.children).flatMap((c) => lines(c));
const rateLimited = () => held(Array.from(screen('../components.html').querySelectorAll('.ct-words')).find((s) => s.textContent?.includes('Too many checks'))!);
const groups = (root: Element) =>
  Array.from(section(root).querySelectorAll('.ct-words__group'), (g) => [g.querySelector('.ct-words__label')?.textContent, Array.from(g.querySelectorAll('.ct-word__text'), (w) => w.textContent)]);

// A section left open would keep its bar's timer running into the next test: Hide words stops it.
afterEach(() => document.querySelectorAll<HTMLButtonElement>('.ct-words__toggle[aria-expanded="true"]').forEach((b) => b.click()));

test('pressing Which words mattered opens the section on its line and bar, and asks for the post’s words (16e)', async () => {
  const { root, asks } = setup();
  expect(page(root)).toEqual(drawn('16d-how-this-score-was-built'));
  toggle(root).focus();
  toggle(root).click();
  await frame();
  expect(toggle(root).getAttribute('aria-expanded')).toBe('true');
  expect([root.querySelector<HTMLElement>('.ct-words__ask')!.hidden, root.querySelector<HTMLElement>('.ct-words__hide')!.hidden]).toEqual([true, false]);
  expect(section(root).hidden).toBe(false);
  expect(section(root).querySelector('[role="status"]')?.textContent).toBe('Working out which words mattered…');
  expect(section(root).querySelector('.ct-progress')?.getAttribute('aria-labelledby')).toBe('words-status');
  expect(asks.map((a) => a.id)).toEqual([f.ids.b]);
  expect(document.activeElement).toBe(toggle(root));
});

test('the answer goes in the section in place, and the page is then 16f', async () => {
  const { root, asks } = setup();
  const button = toggle(root);
  button.focus();
  button.click();
  asks[0]!.resolve(explanation());
  await settle();
  expect(page(root)).toEqual(drawn('16f-words-shown'));
  expect(toggle(root)).toBe(button);
  expect(document.activeElement).toBe(button);
});

test('the words keep their order, at most five a group, and a group with none is left out, label and all', async () => {
  const { root, asks } = setup();
  toggle(root).click();
  const words = ['all', 'free', 'weekends', 'month', 'buses', 'city', 'next'].map((word, i) => ({ word, direction: 'fake', weight: [0.3, 1, 0.5, 0.2, 0.8, 0.1, 0.6][i] }));
  asks[0]!.resolve(explanation([...words, { word: 'council', direction: 'sideways', weight: 1 }]));
  await settle();
  expect(groups(root)).toEqual([['Reads more like false posts, largest first', ['free', 'buses', 'next', 'weekends', 'all']]]);
  expect(Array.from(section(root).querySelectorAll<HTMLElement>('.ct-word__fill'), (b) => b.style.width)).toEqual(['100%', '80%', '60%', '50%', '30%']);
  expect(section(root).querySelector('.ct-words__note')?.textContent).toBe('These show direction and relative size only. They don’t add up to the points above.');
});

test('Hide words closes the section, and opening it again asks again: nothing is kept (Pass 7.9.1)', async () => {
  const { root, asks } = setup();
  toggle(root).click();
  asks[0]!.resolve(explanation());
  await settle();
  toggle(root).click();
  expect(section(root).hidden).toBe(true);
  expect(toggle(root).getAttribute('aria-expanded')).toBe('false');
  toggle(root).click();
  expect(asks).toHaveLength(2);
  expect(groups(root)).toEqual([]);
  expect(section(root).querySelector('.ct-progress')).not.toBeNull();
});

test('a section closed before its answer drops it; opened again, it shows the new answer', async () => {
  const { root, asks } = setup();
  toggle(root).click();
  toggle(root).click();
  asks[0]!.resolve(explanation());
  await settle();
  expect(section(root).hidden).toBe(true);
  expect(groups(root)).toEqual([]);
  toggle(root).click();
  asks[1]!.resolve(explanation(f.words.b, 'unavailable'));
  await answered();
  expect(page(root)).toEqual(drawn('16g-words-not-available'));
});

test('a later ask drops an earlier answer, and calls the earlier request off', async () => {
  const { root, asks } = setup();
  toggle(root).click();
  toggle(root).click();
  toggle(root).click();
  expect(asks.map((a) => a.signal.aborted)).toEqual([true, false]);
  asks[1]!.resolve(explanation());
  await settle();
  asks[0]!.resolve(explanation(f.words.b, 'unavailable'));
  await answered();
  expect(page(root)).toEqual(drawn('16f-words-shown'));
});

test('an answer that comes after the details page was left is dropped, and the bar stopped; the page opens closed again', async () => {
  const { panel, root, asks } = setup(states['16-voted']!);
  await panel.showResult({ ...f.b13(true), ...f.b13Voted(), post: f.b13().post });
  root.querySelector<HTMLAnchorElement>('.ct-links a:first-child')!.click();
  await settle();
  toggle(root).click();
  const fill = section(root).querySelector<HTMLElement>('.ct-progress__fill')!;
  root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
  asks[0]!.resolve(explanation());
  await settle();
  expect(root.querySelector('.ct-words')).toBeNull();
  await frame();
  const width = fill.style.width;
  await new Promise((r) => setTimeout(r, 150));
  expect(fill.style.width).toBe(width);
  root.querySelector<HTMLAnchorElement>('.ct-links a:first-child')!.click();
  await settle();
  expect(section(root).hidden).toBe(true);
  expect(section(root).childNodes).toHaveLength(0);
  expect(asks).toHaveLength(1);
});

test.each([
  ['service_unavailable', new ApiError(503, 'service_unavailable', null, 2), '16h-words-service-busy'],
  ['a request that never reached the service (the busy line, for now)', new ApiError(0, 'network'), '16h-words-service-busy'],
  ['not_found', new ApiError(404, 'not_found'), '16g-words-not-available'],
  ['a code this version doesn’t map', new ApiError(400, 'invalid_request'), '16g-words-not-available'],
  ['an error that isn’t the API’s', new SyntaxError('Unexpected token'), '16g-words-not-available'],
])('%s gives its line in the section, and the page is that screen', async (_, error, name) => {
  const { root, asks } = setup();
  toggle(root).click();
  asks[0]!.reject(error);
  await answered();
  expect(page(root)).toEqual(drawn(name));
});

test('rate_limited has its own line, with Try again (components.html)', async () => {
  const { root, asks } = setup();
  toggle(root).click();
  asks[0]!.reject(new ApiError(429, 'rate_limited', null, 60));
  await answered();
  expect(held(section(root))).toEqual(rateLimited());
});

test.each([
  ['unavailable', explanation(f.words.b, 'unavailable')],
  ['a status this version doesn’t know', explanation(f.words.b, 'partial')],
  ['ready with no words', explanation([])],
])('an answer with no words to show (%s) gives 16g’s line, with nothing to press', async (_, answer) => {
  const { root, asks } = setup();
  toggle(root).click();
  asks[0]!.resolve(answer);
  await answered();
  expect(page(root)).toEqual(drawn('16g-words-not-available'));
});

describe('Try again and retry_after (appendix B.4)', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  test('Try again before retry_after has passed waits out the rest, then asks', async () => {
    const { root, asks } = setup();
    toggle(root).click();
    asks[0]!.reject(new ApiError(503, 'service_unavailable', null, 30));
    await vi.advanceTimersByTimeAsync(FRAME);
    expect(page(root)).toEqual(drawn('16h-words-service-busy'));
    await vi.advanceTimersByTimeAsync(10_000);
    retry(root).click();
    expect(document.activeElement).toBe(toggle(root));
    expect(section(root).querySelector('.ct-progress')).not.toBeNull();
    await vi.advanceTimersByTimeAsync(19_900);
    expect(asks).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(100);
    expect(asks).toHaveLength(2);
    asks[1]!.resolve(explanation());
    await vi.advanceTimersByTimeAsync(0);
    expect(page(root)).toEqual(drawn('16f-words-shown'));
  });

  test('Try again once retry_after has passed asks at once', async () => {
    const { root, asks } = setup();
    toggle(root).click();
    asks[0]!.reject(new ApiError(429, 'rate_limited', null, 2));
    await vi.advanceTimersByTimeAsync(2_000);
    retry(root).click();
    await vi.advanceTimersByTimeAsync(0);
    expect(asks).toHaveLength(2);
  });

  test('opening the section again before retry_after has passed waits too; closed meanwhile, nothing is sent', async () => {
    const { root, asks } = setup();
    toggle(root).click();
    asks[0]!.reject(new ApiError(503, 'service_unavailable', null, 5));
    await vi.advanceTimersByTimeAsync(0);
    toggle(root).click();
    toggle(root).click();
    await vi.advanceTimersByTimeAsync(4_000);
    expect(asks).toHaveLength(1);
    toggle(root).click();
    await vi.advanceTimersByTimeAsync(5_000);
    expect(asks).toHaveLength(1);
    toggle(root).click();
    await vi.advanceTimersByTimeAsync(0);
    expect(asks).toHaveLength(2);
  });
});

describe('an answer’s line is announced (README, Accessibility)', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  test.each([
    ['no word details', (a: Ask) => a.resolve(explanation(f.words.b, 'unavailable')), 'Word details aren’t available for this post.', '16g-words-not-available'],
    ['the service busy', (a: Ask) => a.reject(new ApiError(503, 'service_unavailable', null, 2)), 'CrowdTrust is busy right now. Try again in a moment.', '16h-words-service-busy'],
  ])('%s: the line comes in empty, keeping its height, and is filled a frame later, as the screen draws it', async (_, answer, text, name) => {
    const { root, asks } = setup();
    toggle(root).click();
    answer(asks[0]!);
    await vi.advanceTimersByTimeAsync(0);
    const line = section(root).querySelector<HTMLElement>('[role="status"]')!;
    expect([line.textContent, line.style.minHeight]).toEqual(['', '0px']);
    await vi.advanceTimersByTimeAsync(FRAME);
    expect(line.textContent).toBe(text);
    expect(page(root)).toEqual(drawn(name));
  });
});
