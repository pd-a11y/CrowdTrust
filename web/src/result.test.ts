// The result page (22, 22c to 22l): its markup compared with its screens after the documented fixes, the long text's
// Show all and Show less, and the two dialogs over the page with Which words mattered inside the first.
import * as f from '../../shared/mock/fixtures.ts';
import type { Api } from '@shared/api/client';
import { ApiError } from '@shared/api/errors';
import type { Result } from '@shared/api/types';
import { NOTE_MAX } from '@shared/feedback';
import { applyFixes, lines, screen } from '@shared/test/parity';
import { on, sheetOn } from '@shared/test/states';
import { renderSheet, type Sheet } from '@shared/ui/sheets';
import { ResultDialogs } from './dialogs';
import { fitMore, watchMore } from './more';
import { dialogTitleId, renderWebView } from './view';

const links = { howItWorks: 'how-it-works.html', weighting: 'how-it-works.html#evidence', privacy: 'privacy.html' };
const drawn = (name: string, selector = 'main') => lines(applyFixes(screen(`web/${name}.html`)).querySelector(selector)!);
/** Bound once, as the page does: it listens on the document. */
const fit = watchMore();
/** A native dialog is open without the stub's attribute. */
const shown = (dialog: HTMLDialogElement) => (dialog.removeAttribute('open'), dialog);
/** The answer's turns, then the frame in which the section's line is drawn: a fixed wait could end before it on a busy machine. */
const flush = () => new Promise((r) => setTimeout(() => requestAnimationFrame(r), 0));

/** The page as the result page draws it: header, main, footer in body. */
function page(result: Result) {
  const view = renderWebView({ kind: 'result', result, change: null, notice: null, isNewAccount: false, helpful: null }, on, links);
  document.body.replaceChildren(view);
  return view;
}

/** The long text of 22g and 22h, read from the screen. */
const LONG = screen('web/22g-long-text.html').getElementById('post-text')!.textContent!;
const longResult = (): Result => ({ ...f.pasted13(), post: { ...f.pasted13().post, text: LONG } });

/** Layout jsdom doesn't have: the text is `rows` lines of 20 px. */
function layout(rows: number) {
  const text = document.getElementById('post-text')!;
  vi.spyOn(window, 'getComputedStyle').mockReturnValue({ lineHeight: '20px' } as CSSStyleDeclaration);
  Object.defineProperty(text, 'scrollHeight', { configurable: true, get: () => rows * 20 });
}

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute('open', '');
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.removeAttribute('open');
  };
});

afterEach(() => vi.restoreAllMocks());

beforeEach(() => {
  document.body.replaceChildren();
});

describe('22: the result', () => {
  test('is drawn as its screen draws it, with Show all hidden while the text is whole', () => {
    expect(lines(page(f.pasted13()))).toEqual(drawn('22-result'));
  });

  test('a text of up to eleven lines is left whole; twelve lines are cut at eight (22g)', () => {
    page(f.pasted13());
    const more = document.querySelector<HTMLButtonElement>('.ct-post__more')!;
    layout(11);
    fitMore(more);
    expect(more.hidden).toBe(true);
    expect(document.getElementById('post-text')!.classList.contains('is-cut')).toBe(false);
    layout(12);
    fitMore(more);
    expect(more.hidden).toBe(false);
    expect(document.getElementById('post-text')!.classList.contains('is-cut')).toBe(true);
  });
});

describe('22g and 22h: a long text', () => {
  test('is cut with Show all (22g), shows all of it with Show less (22h), and is cut again', () => {
    page(longResult());
    layout(40);
    fit();
    expect(lines(document.querySelector('main')!)).toEqual(drawn('22g-long-text'));
    const more = document.querySelector<HTMLButtonElement>('.ct-post__more')!;
    more.click();
    expect(lines(document.querySelector('main')!)).toEqual(drawn('22h-long-text-shown'));
    // An open text is left as it is when the window is resized.
    fit();
    expect(document.getElementById('post-text')!.classList.contains('is-cut')).toBe(false);
    more.click();
    expect(lines(document.querySelector('main')!)).toEqual(drawn('22g-long-text'));
  });

  test('Show less brings the button back into view when it has scrolled away', () => {
    page(longResult());
    layout(40);
    fit();
    const more = document.querySelector<HTMLButtonElement>('.ct-post__more')!;
    const scroll = vi.fn();
    more.scrollIntoView = scroll;
    more.getBoundingClientRect = () => ({ top: -50, bottom: -10 }) as DOMRect;
    more.click();
    expect(scroll).not.toHaveBeenCalled();
    more.click();
    expect(scroll).toHaveBeenCalledWith({ block: 'nearest' });
  });
});

describe('22c and 22d: Report a problem', () => {
  const dialog = (sheet: Sheet) => lines(renderSheet(sheet, sheetOn, { howItWorks: links.howItWorks, privacy: links.privacy, privacyOpens: 'same_tab' }, dialogTitleId(sheet)));

  test('22 offers two choices, drawn as 22c draws them', () => {
    expect(dialog({ kind: 'report', factCheck: false, error: null })).toEqual(drawn('22c-report-a-problem', 'dialog.ct-sheet'));
  });

  test('the note stops at the length the API takes', () => {
    const sheet: Sheet = { kind: 'report', factCheck: false, error: null };
    const box = renderSheet(sheet, sheetOn, { howItWorks: links.howItWorks, privacy: links.privacy, privacyOpens: 'same_tab' }, dialogTitleId(sheet)).querySelector('textarea');
    expect(box?.maxLength).toBe(NOTE_MAX);
  });

  test('Send report gives 22d', () => {
    expect(dialog({ kind: 'report_sent' })).toEqual(drawn('22d-report-sent', 'dialog.ct-sheet'));
  });
});

describe('22e and 22f: the dialogs over the result', () => {
  const api = (explanation?: unknown, history: unknown = f.history.pasted13) =>
    ({
      getHistory: vi.fn(async () => {
        if (history === null) throw new ApiError(404, 'not_found');
        return history;
      }),
      explanation: explanation ?? vi.fn(() => new Promise(() => {})),
    }) as unknown as Api;
  const setup = (a: Api = api()) => {
    page(f.pasted13());
    return new ResultDialogs({ api: a, howItWorks: links.howItWorks, currentResult: () => f.pasted13() });
  };
  const open = () => document.querySelector<HTMLDialogElement>('dialog.ct-sheet');

  test('How this score was built is 11d as 22e draws it', async () => {
    await setup().details();
    expect(lines(shown(open()!))).toEqual(drawn('22e-how-this-score-was-built', 'dialog.ct-sheet'));
  });

  test('Score history is 18 as 22f draws it, and its How it works goes to The record on Ethereum', async () => {
    await setup().history();
    expect(lines(shown(open()!))).toEqual(drawn('22f-score-history', 'dialog.ct-sheet'));
    expect(open()!.querySelector('.ct-history__note a')!.getAttribute('href')).toBe('how-it-works.html#record');
  });

  test('Close and Escape close the dialog, and one opens at a time', async () => {
    const dialogs = setup();
    await dialogs.details();
    await dialogs.history();
    expect(document.querySelectorAll('dialog')).toHaveLength(1);
    open()!.querySelector<HTMLButtonElement>('[aria-label="Close"]')!.click();
    expect(open()).toBeNull();
    await dialogs.history();
    open()!.dispatchEvent(new Event('cancel', { cancelable: true }));
    expect(open()).toBeNull();
  });

  test('a dialog is open until it closes, and its closing is told to the host, Close and Escape alike', async () => {
    const closed = vi.fn();
    page(f.pasted13());
    const dialogs = new ResultDialogs({ api: api(), howItWorks: links.howItWorks, currentResult: () => f.pasted13(), closed });
    expect(dialogs.isOpen).toBe(false);
    await dialogs.details();
    expect(dialogs.isOpen).toBe(true);
    open()!.querySelector<HTMLButtonElement>('[aria-label="Close"]')!.click();
    expect(dialogs.isOpen).toBe(false);
    expect(closed).toHaveBeenCalledTimes(1);
    await dialogs.history();
    expect(dialogs.isOpen).toBe(true);
    open()!.dispatchEvent(new Event('cancel', { cancelable: true }));
    expect(dialogs.isOpen).toBe(false);
    expect(closed).toHaveBeenCalledTimes(2);
  });

  test('How this score was built shows the result that is open when its history answers, not the one open at the click', async () => {
    const built = async (atTheClick: Result, atTheAnswer: Result) => {
      let current = atTheClick;
      const dialogs = new ResultDialogs({ api: api(), howItWorks: links.howItWorks, currentResult: () => current });
      const opening = dialogs.details();
      current = atTheAnswer;
      await opening;
      const drawn = lines(shown(open()!));
      open()!.querySelector<HTMLButtonElement>('[aria-label="Close"]')!.click();
      return drawn;
    };
    page(f.b13());
    // The same post drawn again, told apart by the ledger's first row.
    const again: Result = { ...f.b13(), reasons: { ...f.b13().reasons!, baseline: 51 } };
    const ofTheLater = await built(again, again);
    expect(ofTheLater).not.toEqual(await built(f.b13(), f.b13()));
    expect(await built(f.b13(), again)).toEqual(ofTheLater);
  });

  test.each<[string, (dialogs: ResultDialogs) => Promise<void>]>([
    ['How this score was built', (dialogs) => dialogs.details()],
    ['Score history', (dialogs) => dialogs.history()],
  ])('%s is not opened over a sheet opened while its history was read; asked for again, it is', async (_, ask) => {
    const dialogs = setup();
    const opening = ask(dialogs);
    const sheet = document.createElement('dialog');
    sheet.setAttribute('open', '');
    document.body.append(sheet);
    await opening;
    expect(open()).toBeNull();
    expect(dialogs.isOpen).toBe(false);
    sheet.remove();
    await ask(dialogs);
    expect(dialogs.isOpen).toBe(true);
  });

  test('Score history with no history to list opens nothing', async () => {
    await setup(api(undefined, null)).history();
    expect(open()).toBeNull();
  });

  test('How this score was built opens without a history, and leaves the record line out', async () => {
    await setup(api(undefined, null)).details();
    expect(open()!.querySelector('.ct-ledger__row--record')).toBeNull();
  });

  const section = () => open()!.querySelector<HTMLElement>('#words')!;
  /** What js/ct.js does when the button is pressed: the section opens, and sends the event. */
  const ask = () => {
    section().hidden = false;
    section().dispatchEvent(new CustomEvent('ct-words-ask', { bubbles: true }));
  };

  test.each([
    ['22j-words-shown', 'ready', f.wordsFor(f.texts.buses)],
    ['22k-words-not-available', 'unavailable', []],
  ])('the answer for %s goes in the section', async (name, status, words) => {
    await setup(api(vi.fn(async () => ({ status, words, model_version: 'm', text_sha256: 'x' })))).details();
    ask();
    await flush();
    expect(lines(section())).toEqual(drawn(name, '#words'));
  });

  test('a busy service gives 22l’s line with Try again', async () => {
    await setup(api(vi.fn(async () => Promise.reject(new ApiError(503, 'service_unavailable'))))).details();
    ask();
    await flush();
    expect(lines(section())).toEqual(drawn('22l-words-service-busy', '#words'));
  });

  test('the words of the open result are asked for', async () => {
    const explanation = vi.fn(() => new Promise(() => {}));
    await setup(api(explanation)).details();
    ask();
    expect(explanation).toHaveBeenCalledWith(f.pasted13().post.post_id, expect.objectContaining({ signal: expect.any(AbortSignal) }));
  });

  test('a website item has its line on the page and its row in How this score was built, after the author’s record (4.1.6.2)', async () => {
    const label = 'The account belongs to the organisation behind samplecity.example, a website rated 80 out of 100.';
    // Sample B on 12 Oct, had the table of organisation accounts listed its author (system design B.1).
    const b = f.b12();
    const [source, content] = b.reasons!.items;
    const result: Result = {
      ...b,
      score: { ...b.score!, trust_index: 51, blended_index: 51 },
      reasons: { baseline: 50, items: [source!, { factor: 'website', effect: 3, label }, content!] },
      machine: { ...b.machine!, m: 51, website_rating: 80 },
    };
    page(result);
    const rows = Array.from(document.querySelectorAll('.ct-reasons .ct-reason'), (row) => [row.querySelector('.ct-reason__name')?.firstChild?.textContent, row.querySelector('.ct-reason__value')?.textContent]);
    expect(rows).toEqual([
      ['Author’s record', '−6'],
      ['Website', '+3'],
      ['Post text', '+4'],
      ['Voters', '0'],
    ]);
    await new ResultDialogs({ api: api(), howItWorks: links.howItWorks, currentResult: () => result }).details();
    const heads = Array.from(open()!.querySelectorAll('.ct-ledger__head'), (head) => head.firstChild?.textContent);
    expect(heads.slice(0, 5)).toEqual(['Starting point', 'Author’s record', 'Website', 'Post text', 'Model score']);
    expect(open()!.querySelector('.ct-ledger__row:nth-child(3) .ct-ledger__text')?.textContent).toBe(label);
  });
});
