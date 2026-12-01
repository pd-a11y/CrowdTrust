// The home (21, 21b, 21c): the example, the messages under the box and the check, compared with their screens after the
// documented fixes; the example's replay, as js/ct.js's replay() plays it; and the ids of the dialogs over the website's
// pages (26b, 27 to 27g).
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import * as f from '../../shared/mock/fixtures.ts';
import type { Api } from '@shared/api/client';
import { ApiError } from '@shared/api/errors';
import type { Result } from '@shared/api/types';
import { applyFixes, lines, screen } from '@shared/test/parity';
import { sheetOn } from '@shared/test/states';
import { renderSheet, type Sheet } from '@shared/ui/sheets';
import { Example } from './example';
import { Hero } from './hero';
import { dialogTitleId } from './view';

/** js/ct.js's two motions, recorded: the markup is compared as drawn, so nothing may move it here. */
const progress = { finish: vi.fn(), stop: vi.fn() };
const ct = { glide: vi.fn(() => null), progress: vi.fn(() => progress), reducedMotion: vi.fn(() => false) };

/** An IntersectionObserver the test drives: `see()` brings every observed element into view. */
class Observer {
  static all: Observer[] = [];
  readonly targets: Element[] = [];
  disconnected = false;
  constructor(
    private readonly callback: (entries: { isIntersecting: boolean }[]) => void,
    readonly options: { threshold: number },
  ) {
    Observer.all.push(this);
  }
  observe(el: Element) {
    this.targets.push(el);
  }
  disconnect() {
    this.disconnected = true;
  }
  static see() {
    Observer.all.filter((o) => !o.disconnected).forEach((o) => o.callback([{ isIntersecting: true }]));
  }
}

const LINK = f.urls.unreadable;

/** The home page as it loads, from web/index.html. No dialog is open over it, unless `whenClear` keeps what is to be drawn. */
function home(api: Partial<Api> = {}, whenClear = (draw: () => void) => draw()) {
  const doc = new DOMParser().parseFromString(readFileSync(resolve(process.cwd(), 'index.html'), 'utf8'), 'text/html');
  document.body.replaceWith(document.adoptNode(doc.body));
  const opened: Result[] = [];
  const example = new Example(document.querySelector('.ct-example')!);
  const hero = new Hero({ form: document.querySelector('form')!, api: api as Api, whenClear, onResult: (r) => opened.push(r), onLeave: () => example.rest() });
  return { example, hero, opened };
}

/** The bar of 21c is drawn about 1 s in; live it starts at 0 and js/ct.js moves it. */
const atRest = (l: string[]) => l.map((line) => line.replace(/ aria-valuenow="\d+"| data-ct-elapsed="\d+"/g, '').replace(/width: \d+%/, 'width'));
const main = () => lines(document.querySelector('main')!);
const drawn = (name: string) => lines(applyFixes(screen(`web/${name}.html`)).querySelector('main')!);
const pending = () => new Promise<never>(() => {});
const flush = () => new Promise((r) => setTimeout(r, 0));
const alert = () => document.querySelector('.ct-alert');

beforeEach(() => {
  vi.clearAllMocks();
  Observer.all = [];
  window.CT = ct;
  document.documentElement.className = '';
  document.documentElement.removeAttribute('data-ct-replay-on');
  delete (window as Partial<Window & { IntersectionObserver: unknown }>).IntersectionObserver;
});

describe('21: the example', () => {
  test('is drawn as 21 draws it, with the checking block in its cell', () => {
    home().example.show(f.b13(), () => {});
    expect(main()).toEqual(drawn('21-home'));
  });

  test('plays its check once, as js/ct.js does: the bar over 2.4 s, finished at 2.2 s, the cut and the glide at 2.4 s', () => {
    vi.useFakeTimers();
    Object.assign(window, { IntersectionObserver: Observer });
    document.documentElement.classList.add('ct-replay');
    home().example.show(f.b13(), () => {});
    const root = document.documentElement;
    expect(root.hasAttribute('data-ct-replay-on')).toBe(true);
    // It waits for half of the line Checking this post… to be in view.
    expect(Observer.all[0]!.targets[0]!.textContent).toBe('Checking this post…');
    expect(Observer.all[0]!.options.threshold).toBe(0.5);
    expect(ct.progress).not.toHaveBeenCalled();
    Observer.see();
    expect(ct.progress).toHaveBeenCalledWith(document.querySelector('.ct-example__checking .ct-progress'), { typical: 2400, elapsed: 0 });
    vi.advanceTimersByTime(2199);
    expect(progress.finish).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(progress.finish).toHaveBeenCalledTimes(1);
    expect(root.classList.contains('ct-replay')).toBe(true);
    vi.advanceTimersByTime(200);
    expect(root.classList.contains('ct-replay')).toBe(false);
    expect(ct.glide).toHaveBeenCalledWith(document.querySelector('.ct-strip'));
    // Once: the page stays as drawn.
    vi.advanceTimersByTime(10000);
    expect(ct.glide).toHaveBeenCalledTimes(1);
    expect(main()).toEqual(drawn('21-home'));
    vi.useRealTimers();
  });

  test('is simply the result without the head script’s class, and its marker glides when it comes into view', () => {
    Object.assign(window, { IntersectionObserver: Observer });
    home().example.show(f.b13(), () => {});
    expect(ct.progress).not.toHaveBeenCalled();
    expect(ct.glide).not.toHaveBeenCalled();
    expect(Observer.all[0]!.targets[0]).toBe(document.querySelector('.ct-strip'));
    expect(Observer.all[0]!.options.threshold).toBe(0.6);
    Observer.see();
    expect(ct.glide).toHaveBeenCalledTimes(1);
  });

  test('with reduced motion the class goes and the marker is placed at once', () => {
    ct.reducedMotion.mockReturnValue(true);
    Object.assign(window, { IntersectionObserver: Observer });
    document.documentElement.classList.add('ct-replay');
    home().example.show(f.b13(), () => {});
    expect(document.documentElement.classList.contains('ct-replay')).toBe(false);
    expect(ct.glide).toHaveBeenCalledTimes(1);
    expect(Observer.all).toHaveLength(0);
    ct.reducedMotion.mockReturnValue(false);
  });

  test('a page that opens at a later moment draws it at rest, as 21b and 21c do', () => {
    home();
    new Example(document.querySelector('.ct-example')!, true).show(f.b13(), () => {});
    const example = (l: string[]) => l.slice(l.findIndex((x) => x.includes('ct-section"')));
    expect(example(main())).toEqual(example(drawn('21b-home-couldnt-read')));
  });

  test('Try this example opens the example’s result', () => {
    const onTry = vi.fn();
    home().example.show(f.b13(), onTry);
    document.querySelector<HTMLButtonElement>('.ct-example__result > .ct-button')!.click();
    expect(onTry).toHaveBeenCalledTimes(1);
  });
});

describe('21b: a message under the box', () => {
  test('a link that can’t be read keeps the link, with the message under it; the example comes to rest', () => {
    const { example, hero } = home();
    example.show(f.b13(), () => {});
    hero.box.defaultValue = LINK;
    hero.show({ key: 'Couldn’t read this post.', rest: 'It may have been deleted. Paste the text instead.', invalid: true });
    expect(main()).toEqual(drawn('21b-home-couldnt-read'));
  });

  test('editing clears it, and the box is described as before', () => {
    const { hero } = home();
    hero.box.value = LINK;
    hero.show({ key: 'Couldn’t read this post.', rest: 'It may have been deleted. Paste the text instead.', invalid: true });
    hero.box.value = `${LINK} `;
    hero.box.dispatchEvent(new Event('input'));
    expect(alert()).toBeNull();
    expect(hero.box.hasAttribute('aria-invalid')).toBe(false);
    expect(hero.box.getAttribute('aria-describedby')).toBe('paste-note paste-keys');
    expect(hero.box.value).toBe(`${LINK} `);
  });

  test('an empty box, or over 5,000 characters, says so before anything is sent (01b, 01c), and focus stays in the box', () => {
    const check = vi.fn(pending);
    const { hero } = home({ check });
    document.querySelector<HTMLButtonElement>('button[type="submit"]')!.focus();
    hero.submit();
    expect(alert()?.textContent).toBe('Nothing to check yet. Paste a link to a post, or the text itself.');
    expect(alert()?.id).toBe('paste-error');
    expect(hero.box.getAttribute('aria-invalid')).toBe('true');
    expect(document.activeElement).toBe(hero.box);
    hero.box.value = f.texts.article;
    hero.submit();
    expect(alert()?.textContent).toBe('Over 5,000 characters. Paste just the part that makes the claim.');
    expect(check).not.toHaveBeenCalled();
  });
});

describe('21c: the check runs on the home', () => {
  test('Checking this post… and the bar take the place of the box and Check, which the card keeps', () => {
    const check = vi.fn(pending);
    const { example, hero } = home({ check });
    example.show(f.b13(), () => {});
    hero.box.value = f.texts.buses;
    hero.submit();
    expect(check).toHaveBeenCalledWith({ text: f.texts.buses }, expect.objectContaining({ signal: expect.any(AbortSignal) }));
    expect(atRest(main())).toEqual(atRest(drawn('21c-home-checking')));
    expect(ct.progress).toHaveBeenCalledWith(document.querySelector('#checking-title + .ct-progress'), { typical: 10000, elapsed: 0 });
    expect(hero.checking).toBe(true);
  });

  test('Cancel returns to the box with its text, and drops the request', () => {
    let signal: AbortSignal | undefined;
    const { hero } = home({ check: vi.fn((_, o) => ((signal = o?.signal), pending())) });
    hero.box.value = f.texts.buses;
    hero.submit();
    document.querySelector<HTMLButtonElement>('#checking-cancel')!.click();
    expect(signal?.aborted).toBe(true);
    expect(hero.checking).toBe(false);
    expect(document.querySelector('form.ct-hero__card #paste')).toBe(hero.box);
    expect(hero.box.value).toBe(f.texts.buses);
    expect(document.activeElement).toBe(hero.box);
    expect(alert()).toBeNull();
    expect(progress.stop).toHaveBeenCalled();
  });

  test('the service’s typical time carries the bar on from where it is', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    let onProgress: ((p: { stage: 'scoring'; typical_seconds: number }) => void) | undefined;
    const { hero } = home({ check: vi.fn((_, o) => ((onProgress = o?.onProgress), pending())) });
    hero.box.value = f.texts.buses;
    hero.submit();
    vi.advanceTimersByTime(4000);
    onProgress?.({ stage: 'scoring', typical_seconds: 12 });
    expect(ct.progress).toHaveBeenLastCalledWith(document.querySelector('.ct-progress'), { typical: 12000, elapsed: 4000 });
    onProgress?.({ stage: 'scoring', typical_seconds: 12 });
    expect(ct.progress).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });

  test('a result this version can draw opens the result page', async () => {
    const { hero, opened } = home({ check: vi.fn(async () => ({ result: f.pasted13(), fromCache: false })) });
    hero.box.value = f.texts.buses;
    hero.submit();
    await flush();
    expect(opened).toEqual([f.pasted13()]);
    expect(progress.finish).toHaveBeenCalled();
  });

  const failures: [string, unknown, string, string, boolean][] = [
    ['deleted (04)', new ApiError(422, 'post_unreadable', 'deleted'), LINK, 'Couldn’t read this post. It may have been deleted. Paste the text instead.', true],
    ['X didn’t respond (04b)', new ApiError(422, 'post_unreadable', 'unavailable'), f.urls.unavailable, 'Couldn’t read this post. X didn’t respond. Check again in a moment.', false],
    ['private (04c)', new ApiError(422, 'post_unreadable', 'private'), f.urls.private, 'This post is private. CrowdTrust reads public posts only.', true],
    ['a link CrowdTrust doesn’t open (04d)', new ApiError(422, 'post_unreadable', 'unsupported_link'), f.urls.shortLink, 'Can’t use this link. CrowdTrust reads links to posts on X. Paste the post’s own link, or its text.', true],
    ['a reason this version doesn’t know', new ApiError(422, 'post_unreadable', 'geo_blocked' as never), LINK, 'Couldn’t read this post. CrowdTrust reads public posts only.', true],
    ['busy (20)', new ApiError(503, 'service_unavailable'), f.texts.buses, 'CrowdTrust is busy right now. Your text is kept. Try again in a moment.', false],
    ['too many checks (20b)', new ApiError(429, 'rate_limited'), f.texts.buses, 'Too many checks in a short time. Try again in a minute.', false],
    ['a post that can’t be checked (20c)', new ApiError(422, 'check_failed'), f.texts.buses, 'CrowdTrust can’t check this post. The service is working, so trying again won’t help. Change the text, or check another post.', false],
    ['a link that can’t be checked (20c)', new ApiError(422, 'check_failed'), f.urls.b, 'CrowdTrust can’t check this post. The service is working, so trying again won’t help.', false],
    ['no connection (20d)', new ApiError(0, 'network'), f.texts.buses, 'Can’t reach CrowdTrust. Your text is kept. Check your connection, then try again.', false],
    ['an answer this version doesn’t know (20e)', new ApiError(200, 'unknown'), f.texts.buses, 'This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.', false],
    ['an error code this version doesn’t map (20e)', new ApiError(409, 'already_running'), f.texts.buses, 'This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.', false],
    ['something that isn’t the API’s (20e)', new SyntaxError('Unexpected token'), f.texts.buses, 'This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.', false],
  ];

  test.each(failures)('%s: the box comes back with its text and the message under it', async (_, error, text, message, invalid) => {
    const { hero, opened } = home({ check: vi.fn(() => Promise.reject(error)) });
    hero.box.value = text;
    hero.submit();
    await flush();
    expect(hero.checking).toBe(false);
    expect(hero.box.value).toBe(text);
    expect(alert()?.textContent).toBe(message);
    expect(alert()?.getAttribute('role')).toBe('alert');
    // Under the box, before Check, as 21b draws it.
    expect(alert()?.previousElementSibling?.id).toBe('paste-keys');
    // About what is in the box (21b): the box is invalid and described by it. About the service: it stands on its own.
    expect(hero.box.getAttribute('aria-invalid')).toBe(invalid ? 'true' : null);
    expect(hero.box.getAttribute('aria-describedby')).toBe(invalid ? 'paste-error paste-note paste-keys' : 'paste-note paste-keys');
    expect(document.activeElement).toBe(hero.box);
    expect(opened).toEqual([]);
  });

  test('a result this version can’t draw is an answer it can’t show (20e)', async () => {
    const odd = { ...f.pasted13(), score: { ...f.pasted13().score!, band: 'mostly_true' } } as unknown as Result;
    const { hero, opened } = home({ check: vi.fn(async () => ({ result: odd, fromCache: false })) });
    hero.box.value = f.texts.buses;
    hero.submit();
    await flush();
    expect(opened).toEqual([]);
    expect(alert()?.textContent).toBe('This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.');
  });

  describe('with a dialog open over the page (27 to 27g)', () => {
    /** The check has its answer, and the dialog is open until `close()`. */
    async function answered(check: () => Promise<{ result: Result; fromCache: boolean }>) {
      const waiting: (() => void)[] = [];
      const s = home({ check: vi.fn(check) }, (draw) => void waiting.push(draw));
      s.hero.box.value = f.texts.buses;
      s.hero.submit();
      await flush();
      expect(s.hero.checking).toBe(true);
      expect(s.opened).toEqual([]);
      return { ...s, waiting, close: () => waiting.splice(0).forEach((draw) => draw()) };
    }
    const result = async () => ({ result: f.pasted13(), fromCache: false });

    test('the result page opens when the dialog has closed', async () => {
      const { opened, close } = await answered(result);
      expect(progress.finish).toHaveBeenCalled();
      close();
      expect(opened).toEqual([f.pasted13()]);
    });

    test.each<[string, () => Promise<{ result: Result; fromCache: boolean }>, string]>([
      ['busy (20)', () => Promise.reject(new ApiError(503, 'service_unavailable')), 'CrowdTrust is busy right now.'],
      ['a result it can’t draw (20e)', async () => ({ result: { ...f.pasted13(), score: { ...f.pasted13().score!, band: 'mostly_true' } } as unknown as Result, fromCache: false }), 'This version can’t show the answer.'],
    ])('so does the message: %s', async (_, check, message) => {
      const { hero, close } = await answered(check);
      expect(alert()).toBeNull();
      close();
      expect(alert()?.textContent).toContain(message);
      expect(hero.checking).toBe(false);
    });

    test('a check called off by then opens nothing, and one called off before its answer waits for nothing', async () => {
      const { hero, opened, close } = await answered(result);
      hero.cancel();
      close();
      expect(opened).toEqual([]);
      expect(alert()).toBeNull();
      let refuse!: (e: unknown) => void;
      const waiting: (() => void)[] = [];
      const late = home({ check: vi.fn(() => new Promise<never>((_, reject) => (refuse = reject))) }, (draw) => void waiting.push(draw));
      late.hero.box.value = f.texts.buses;
      late.hero.submit();
      late.hero.cancel();
      refuse(new ApiError(0, 'aborted'));
      await flush();
      expect(waiting).toEqual([]);
    });
  });

  test('a new check clears the message first', () => {
    const { hero } = home({ check: vi.fn(pending) });
    hero.box.value = LINK;
    hero.show({ key: 'Couldn’t read this post.', rest: 'It may have been deleted. Paste the text instead.', invalid: true });
    hero.submit();
    expect(document.querySelector('.ct-hero__kept .ct-alert')).toBeNull();
    expect(hero.box.hasAttribute('aria-invalid')).toBe(false);
  });
});

describe('the dialogs over the website’s pages take their screens’ ids', () => {
  const EMAIL = 'sample.reader@example.com';
  const links = { howItWorks: 'how-it-works.html', privacy: 'privacy.html', privacyOpens: 'same_tab' } as const;
  const dialogs: [string, Sheet][] = [
    ['26b-delete-account', { kind: 'delete' }],
    ['27-sign-in', { kind: 'choose', from: 'page' }],
    ['27b-sign-in-email', { kind: 'sign_in', email: EMAIL, error: null }],
    ['27c-privacy-notice', { kind: 'privacy', next: 'email' }],
    ['27d-sign-up-email', { kind: 'sign_up', email: EMAIL, error: null }],
    ['27e-verify-email', { kind: 'verify', email: EMAIL, vote: null, notYet: false }],
    ['27f-reset-password', { kind: 'reset', email: EMAIL, error: null }],
    ['27g-check-email', { kind: 'reset_sent', email: EMAIL }],
  ];

  test.each(dialogs)('%s', (name, sheet) => {
    const expected = applyFixes(screen(`web/${name}.html`)).querySelector('dialog.ct-sheet')!;
    expect(lines(renderSheet(sheet, sheetOn, links, dialogTitleId(sheet)))).toEqual(lines(expected));
  });

  test('27c’s link to the privacy policy stays in the same tab', () => {
    const notice = renderSheet({ kind: 'privacy', next: 'email' }, sheetOn, links, dialogTitleId({ kind: 'privacy', next: 'email' }));
    const link = notice.querySelector<HTMLAnchorElement>('.ct-sheet__link a')!;
    expect(link.getAttribute('href')).toBe('privacy.html');
    expect(link.hasAttribute('target')).toBe(false);
  });

  test('Report a problem and Report sent take report-title (22c, 22d)', () => {
    expect(dialogTitleId({ kind: 'report', factCheck: false, error: null })).toBe('report-title');
    expect(dialogTitleId({ kind: 'report_sent' })).toBe('report-title');
  });
});
