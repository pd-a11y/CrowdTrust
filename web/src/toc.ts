// The list "On this page" beside a long page (23, 30): its current item follows the section being read. The page's HTML
// marks the first item, so without the script, or before it runs, the first is current. js/ct.js has nothing for it.

/** Where the page stands, as the rule reads it. */
export interface Place {
  /** Each section heading's top, from the top of the window, in the list's order. */
  tops: readonly number[];
  /** The window's height. */
  height: number;
  /** How far the page is scrolled. */
  scrolled: number;
  /** What is left to scroll, down to the page's end. */
  left: number;
  /** The section whose item was clicked or whose fragment the address names, while the reader has not moved the page since; -1 for none. */
  chosen: number;
}

/** Away from the page's two ends, a heading that has passed this share of the window, from its top, has its section on screen. */
export const LINE = 0.25;

/**
 * The line, from the top of the window, that a heading has to pass for its section to be current. It sits a quarter of
 * the way down the window; at the top of the page it starts at the window's top and goes down with the scroll, and
 * over the last window's height of scrolling it goes down to the window's bottom, so the last sections, whose headings
 * cannot reach the quarter line, are each current in turn. It never goes up as the page is scrolled down, and the
 * headings only go up, so each heading crosses it once, in order: none is skipped. A page that does not scroll has it
 * at the top.
 */
export function lineAt(scrolled: number, left: number, height: number): number {
  const range = scrolled + left;
  if (range <= 0 || height <= 0) return 0;
  return Math.max(Math.min(scrolled, height * LINE), height - (left * height) / Math.min(range, height));
}

/**
 * The section being read: the one the reader chose, while they have not moved the page since; otherwise the last
 * section whose heading's top is at or above the line (lineAt); before the first heading, the first section.
 */
export function currentSection({ tops, height, scrolled, left, chosen }: Place): number {
  if (tops.length === 0) return -1;
  if (chosen >= 0 && chosen < tops.length) return chosen;
  const line = lineAt(scrolled, left, height);
  let current = 0;
  tops.forEach((top, i) => {
    if (top <= line) current = i;
  });
  return current;
}

/** Marks item `index` as the current one, and only it: its `li` has is-current, its link aria-current="location". */
export function markCurrent(items: readonly HTMLLIElement[], index: number): void {
  items.forEach((li, i) => {
    li.classList.toggle('is-current', i === index);
    const link = li.querySelector('a');
    if (i === index) link?.setAttribute('aria-current', 'location');
    else link?.removeAttribute('aria-current');
  });
}

const idOf = (hash: string) => {
  try {
    return decodeURIComponent(hash.replace(/^#/, ''));
  } catch {
    return '';
  }
};

/** Follows the reading position on a page with the list; a page without it is left as it is. Call once. */
export function watchToc(doc: Document = document): void {
  const items = Array.from(doc.querySelectorAll<HTMLLIElement>('.ct-toc li'));
  const ids = items.map((li) => idOf(li.querySelector('a')?.getAttribute('href') ?? ''));
  const headings = ids.map((id) => (id ? doc.getElementById(id) : null));
  if (items.length === 0 || headings.some((h) => h === null)) return;
  const win = doc.defaultView ?? window;
  const root = doc.documentElement;
  let chosen = -1;

  // `moved`: the page has moved. A chosen section is let go once its heading is off the screen; a click or a fragment is
  // marked before the browser has moved the page to its heading, so that alone never lets it go.
  const update = (moved: boolean) => {
    const height = win.innerHeight;
    if (moved && chosen >= 0) {
      const r = headings[chosen]!.getBoundingClientRect();
      if (r.bottom <= 0 || r.top >= height) chosen = -1;
    }
    const scrolled = Math.max(0, win.scrollY);
    const left = Math.max(0, root.scrollHeight - height - scrolled);
    const tops = headings.map((h) => h!.getBoundingClientRect().top);
    markCurrent(items, currentSection({ tops, height, scrolled, left, chosen }));
  };
  const choose = (hash: string) => {
    chosen = ids.indexOf(idOf(hash));
    update(false);
  };
  // The reader moving the page lets the choice go: the wheel, a touch, a key, a press on the scroll bar or the page.
  const letGo = () => {
    chosen = -1;
  };

  doc.addEventListener('click', (e) => {
    const link = e.target instanceof Element ? e.target.closest<HTMLAnchorElement>('.ct-toc a') : null;
    if (link) choose(link.getAttribute('href') ?? '');
  });
  for (const type of ['wheel', 'touchstart', 'keydown', 'mousedown'] as const) win.addEventListener(type, letGo, { passive: true, capture: true });
  // A click, back and forward: the address's fragment is the section chosen; with none, the position decides.
  win.addEventListener('hashchange', () => choose(win.location.hash));
  win.addEventListener('scroll', () => update(true), { passive: true });
  win.addEventListener('resize', () => update(true));
  choose(win.location.hash);
}
