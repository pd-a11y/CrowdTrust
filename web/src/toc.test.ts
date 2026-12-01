// The list "On this page" (23, 30): the rule that picks the current section, apart from the page, and the marking on
// the list as the pages draw it.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { currentSection, LINE, lineAt, markCurrent, watchToc } from './toc';

describe('the line a heading has to pass', () => {
  test('is at the top of the window at the top of the page', () => {
    expect(lineAt(0, 2000, 800)).toBe(0);
    expect(lineAt(0, 300, 800)).toBe(0);
  });

  test('is at the bottom of the window at the end of the page', () => {
    expect(lineAt(2000, 0, 800)).toBe(800);
    expect(lineAt(300, 0, 800)).toBe(800);
  });

  test('is a quarter of the way down in the middle of a long page', () => {
    expect(lineAt(1000, 1000, 800)).toBe(800 * LINE);
    expect(lineAt(3000, 3000, 1400)).toBe(1400 * LINE);
  });

  test('goes from the top to the bottom over the whole scroll of a page that scrolls less than a window', () => {
    expect(lineAt(150, 150, 800)).toBe(400);
    expect(lineAt(75, 225, 800)).toBe(200);
  });

  test('is at the top of a page that does not scroll', () => {
    expect(lineAt(0, 0, 800)).toBe(0);
  });

  test('never goes up as the page is scrolled down', () => {
    for (const height of [600, 800, 1400]) {
      for (const range of [100, 552, 1327, 5000]) {
        let last = -Infinity;
        for (let scrolled = 0; scrolled <= range; scrolled++) {
          const line = lineAt(scrolled, range - scrolled, height);
          expect(line).toBeGreaterThanOrEqual(last);
          last = line;
        }
      }
    }
  });
});

describe('the current section', () => {
  const place = { height: 800, scrolled: 1000, left: 1000, chosen: -1 };

  test('is the last whose heading is at or above the line', () => {
    expect(currentSection({ ...place, tops: [-900, -300, 120, 700] })).toBe(2);
    expect(currentSection({ ...place, tops: [-900, -300, 201, 700] })).toBe(1);
    expect(currentSection({ ...place, tops: [-900, -300, 800 * LINE, 700] })).toBe(2);
  });

  test('is the first before the first heading', () => {
    expect(currentSection({ ...place, scrolled: 0, left: 2000, tops: [400, 900, 1500] })).toBe(0);
  });

  test('is the last at the end of the page', () => {
    expect(currentSection({ ...place, scrolled: 2000, left: 0, tops: [-900, 100, 500] })).toBe(2);
  });

  test('is the one chosen while the reader has not moved the page, at the end too', () => {
    expect(currentSection({ ...place, scrolled: 2000, left: 0, tops: [-900, 100, 500], chosen: 1 })).toBe(1);
    expect(currentSection({ ...place, tops: [-900, 100, 500], chosen: 2 })).toBe(2);
    expect(currentSection({ ...place, tops: [-900, 100, 500], chosen: 7 })).toBe(1);
  });

  test('is none without sections', () => {
    expect(currentSection({ ...place, tops: [] })).toBe(-1);
  });
});

/** The current sections seen while the page is scrolled from its top to its end in steps of `step` px, each once, in the order seen. */
function sweep(docTops: readonly number[], range: number, height: number, step = 10) {
  const seen: number[] = [];
  for (let scrolled = 0; ; scrolled = Math.min(range, scrolled + step)) {
    const tops = docTops.map((top) => top - scrolled);
    const i = currentSection({ tops, height, scrolled, left: range - scrolled, chosen: -1 });
    if (seen.at(-1) !== i) seen.push(i);
    if (scrolled === range) return seen;
  }
}
const inOrder = (n: number) => Array.from({ length: n }, (_, i) => i);

describe('scrolled from the top to the end, every item is current in turn, none skipped', () => {
  // The two pages at the wide layout, 1280 px wide, as Chromium lays them out: the headings' tops from the top of the
  // document, in the list's order, and the most the page can scroll.
  const HOW = [278, 774, 1063, 1511, 1727, 2219];
  const PRIVACY = [252, 750, 960, 1122, 1330, 1504, 1712];

  test.each([
    ['how-it-works.html', 600, HOW, 2127],
    ['how-it-works.html', 1400, HOW, 1327],
    ['privacy.html', 600, PRIVACY, 1352],
    ['privacy.html', 1400, PRIVACY, 552],
  ] as const)('%s in a window %i px tall', (_, height, docTops, range) => {
    expect(sweep(docTops, range, height)).toEqual(inOrder(docTops.length));
  });

  test('a very short first section', () => {
    expect(sweep([100, 140, 900, 1700], 1800, 800)).toEqual(inOrder(4));
  });

  test('the last three headings close together', () => {
    expect(sweep([100, 900, 2400, 2460, 2520], 1900, 800)).toEqual(inOrder(5));
  });

  test('a page that scrolls less than a window', () => {
    expect(sweep([50, 400, 700, 900], 300, 800)).toEqual(inOrder(4));
  });
});

/** A page's body as its HTML file has it; the script tags are left out. */
function load(file: string) {
  const html = readFileSync(resolve(import.meta.dirname, '..', file), 'utf8');
  document.body.innerHTML = /<body[^>]*>([\s\S]*)<\/body>/.exec(html)![1]!.replace(/<script[\s\S]*?<\/script>/g, '');
}

const items = () => Array.from(document.querySelectorAll<HTMLLIElement>('.ct-toc li'));
const current = () => items().flatMap((li, i) => (li.classList.contains('is-current') ? [i] : []));
/** A click on item i; the browser's own move to the fragment is held back, so no hashchange reaches a later test. */
function press(i: number) {
  const link = items()[i]!.querySelector('a')!;
  link.addEventListener('click', (e) => e.preventDefault(), { once: true });
  link.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
}
const marked = () => items().flatMap((li, i) => (li.querySelector('a')?.getAttribute('aria-current') === 'location' ? [i] : []));

describe.each(['how-it-works.html', 'privacy.html'])('the list on %s', (file) => {
  afterEach(() => {
    history.replaceState(null, '', location.pathname);
    document.body.innerHTML = '';
  });

  test('its HTML marks the first item', () => {
    load(file);
    expect(current()).toEqual([0]);
    expect(marked()).toEqual([0]);
  });

  test('marks one item, and its link only', () => {
    load(file);
    for (let i = items().length - 1; i >= 0; i--) {
      markCurrent(items(), i);
      expect(current()).toEqual([i]);
      expect(marked()).toEqual([i]);
    }
  });

  test('a click on an item makes it current, the last one included', () => {
    load(file);
    watchToc();
    for (let i = items().length - 1; i >= 0; i--) {
      press(i);
      expect(current()).toEqual([i]);
      expect(marked()).toEqual([i]);
    }
  });

  test('a fragment in the address marks its item', () => {
    load(file);
    const last = items().at(-1)!.querySelector('a')!.getAttribute('href')!;
    history.replaceState(null, '', last);
    watchToc();
    expect(current()).toEqual([items().length - 1]);
    expect(marked()).toEqual([items().length - 1]);
  });
});

describe('the list follows the page as it moves', () => {
  // Section i's heading stands at i × 400 − 1000 px from the top of jsdom's 768 px window. jsdom's page does not
  // scroll, so its line is at the window's top unless a test gives the page a position.
  const tops = new Map<string, number>();
  beforeEach(() => {
    load('privacy.html');
    items().forEach((li, i) => tops.set(li.querySelector('a')!.getAttribute('href')!.slice(1), i * 400 - 1000));
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const top = tops.get(this.id) ?? 0;
      return { top, bottom: top + 30, left: 0, right: 0, width: 0, height: 30, x: 0, y: top, toJSON: () => ({}) } as DOMRect;
    });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    history.replaceState(null, '', location.pathname);
    document.body.innerHTML = '';
  });
  const scroll = () => window.dispatchEvent(new Event('scroll'));

  test('a scroll marks the section whose heading has passed the line', () => {
    watchToc();
    scroll();
    expect(current()).toEqual([2]);
    expect(marked()).toEqual([2]);
  });

  test('a scroll reads the position of the page: near the end the line is low in the window', () => {
    // 1000 px scrolled of 1100 in jsdom's 768 px window: the line is at 768 − 100 = 668 px, below the quarter line.
    vi.spyOn(window, 'scrollY', 'get').mockReturnValue(1000);
    vi.spyOn(document.documentElement, 'scrollHeight', 'get').mockReturnValue(768 + 1100);
    watchToc();
    scroll();
    expect(current()).toEqual([4]);
    expect(marked()).toEqual([4]);
  });

  // The reader moving the page: the wheel, a touch, a key, a press on the scroll bar or the page.
  test.each([
    ['the wheel', () => new WheelEvent('wheel', { deltaY: 40, bubbles: true })],
    ['a touch', () => new Event('touchstart', { bubbles: true })],
    ['a key', () => new KeyboardEvent('keydown', { key: 'PageDown', bubbles: true })],
    ['a press', () => new MouseEvent('mousedown', { bubbles: true })],
  ])('a clicked item stays current while its heading is on screen, until the reader moves the page: %s', (_, event) => {
    watchToc();
    press(4);
    scroll();
    expect(current()).toEqual([4]);
    document.body.dispatchEvent(event());
    scroll();
    expect(current()).toEqual([2]);
    expect(marked()).toEqual([2]);
  });

  test('a clicked item is let go once the page has moved its heading off the screen', () => {
    watchToc();
    press(6);
    expect(current()).toEqual([6]);
    scroll();
    expect(current()).toEqual([2]);
  });
});

test('a page without the list is left as it is', () => {
  document.body.innerHTML = '<main><h2 id="a">A</h2></main>';
  expect(() => watchToc()).not.toThrow();
  expect(document.body.innerHTML).toBe('<main><h2 id="a">A</h2></main>');
});
