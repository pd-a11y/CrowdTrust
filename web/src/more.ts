// A long text on the result page: eight lines show, with Show all under them (22g, 22h). js/ct.js does this for the
// buttons that are in the page when it loads; the result page draws its card later, so the same rules are here.

/** Eight lines show (components.css); a text is cut only if that hides more than three, so a line or two is never hidden. */
const MORE = { lines: 8, slack: 3 };

const button = () => document.querySelector<HTMLButtonElement>('.ct-post__more');
const textOf = (more: HTMLElement) => document.getElementById(more.getAttribute('aria-controls') ?? '');

/** Counts the text's lines as it would be whole, then cuts it or leaves it. A text that is open is left as it is. */
export function fitMore(more: HTMLButtonElement): void {
  const text = textOf(more);
  if (!text || more.getAttribute('aria-expanded') === 'true') return;
  text.classList.remove('is-cut');
  const line = parseFloat(getComputedStyle(text).lineHeight);
  const long = line > 0 && Math.round(text.scrollHeight / line) > MORE.lines + MORE.slack;
  text.classList.toggle('is-cut', long);
  more.hidden = !long;
}

/** Show all and Show less. Back at eight lines everything under the text has moved up: the button stays in view. */
function toggle(more: HTMLButtonElement): void {
  const text = textOf(more);
  if (!text) return;
  const open = more.getAttribute('aria-expanded') !== 'true';
  more.setAttribute('aria-expanded', String(open));
  more.textContent = open ? 'Show less' : 'Show all';
  text.classList.toggle('is-cut', !open);
  if (open) return;
  const r = more.getBoundingClientRect();
  if (r.top < 0 || r.bottom > innerHeight) more.scrollIntoView({ block: 'nearest' });
}

/** Fits the card now, and again on a resize and when the fonts load, which move the line breaks. Call once; the result is `fit`. */
export function watchMore(): () => void {
  const fit = () => {
    const more = button();
    if (more) fitMore(more);
  };
  document.addEventListener('click', (e) => {
    const more = e.target instanceof Element ? e.target.closest<HTMLButtonElement>('.ct-post__more') : null;
    if (more) toggle(more);
  });
  addEventListener('resize', fit);
  void document.fonts?.ready.then(fit);
  return fit;
}
