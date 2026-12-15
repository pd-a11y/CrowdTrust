import * as f from '../../mock/fixtures.ts';
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { CheckRequest, Result } from '../api/types';
import { localFeedback } from '../feedback';
import { Panel, type CheckInput, type LastSeen, type PanelHost } from './controller';

interface Options {
  lastSeen?: LastSeen;
  getPost?: (id: string, o?: { signal?: AbortSignal }) => Promise<Result>;
  host?: Partial<PanelHost>;
}

function setup(check: (req: CheckRequest, signal?: AbortSignal) => Promise<Result>, { lastSeen, getPost, host }: Options = {}) {
  const requests: CheckRequest[] = [];
  const api = {
    check: async (req: CheckRequest, o?: { signal?: AbortSignal }) => {
      requests.push(req);
      return { result: await check(req, o?.signal), fromCache: false };
    },
    getHistory: async () => f.history.b14,
    getPost: getPost ?? (async () => f.b13()),
    getMe: async () => f.user14(),
  } as unknown as Api;
  const results: (Result | null)[] = [];
  const root = document.createElement('div');
  document.body.replaceChildren(root);
  const panel = new Panel(root, { api, links: { howItWorks: '/how', weighting: '/how#evidence', privacy: '/privacy' }, lastSeen, onResult: (r) => results.push(r), ...host });
  return { panel, root, requests, results };
}

const text = (root: Element, sel: string) => root.querySelector(sel)?.textContent;
const settle = () => new Promise((r) => setTimeout(r, 0));
const box = (root: Element) => root.querySelector<HTMLTextAreaElement>('#paste')!;
const button = (root: Element) => root.querySelector<HTMLButtonElement>('.ct-paste .ct-button')!;
/** What Enter in the box does: `js/ct.js` submits the form (README, Accessibility). */
const enter = (root: Element) => root.querySelector<HTMLFormElement>('form.ct-paste')!.requestSubmit();
const type = (root: Element, value: string) => {
  box(root).value = value;
  box(root).dispatchEvent(new Event('input', { bubbles: true }));
};

test('a pasted link shows progress, then the result', async () => {
  let resolve!: (r: Result) => void;
  const { panel, root, requests, results } = setup(() => new Promise((r) => (resolve = r)));
  panel.checkText(f.urls.b);
  expect(text(root, 'h1')).toBe('Checking this post…');
  expect(text(root, '.ct-post__text')).toBe(f.urls.b);
  resolve(f.b13());
  await settle();
  expect(requests).toEqual([{ url: f.urls.b }]);
  expect(text(root, '#verdict-title')).toBe('Trust Index 51 out of 100: Uncertain');
  expect(results.at(-1)?.post.post_id).toBe(f.ids.b);
});

test('the box says what it stores and how Enter works, and asks touch keyboards for Go', () => {
  const { root } = setup(async () => f.b13());
  expect(box(root).getAttribute('aria-describedby')).toBe('paste-note paste-keys');
  expect(box(root).getAttribute('enterkeyhint')).toBe('go');
  expect(text(root, '#paste-note')).toBe('Paste public posts only. Pasted text is stored with its result.');
  expect(text(root, '#paste-keys')).toBe('Press Enter to check. Shift and Enter starts a new line.');
});

test('Enter belongs to ct.js: Ctrl+Enter in the box sends nothing of its own', async () => {
  const { root, requests } = setup(async () => f.b13());
  box(root).value = f.texts.buses;
  box(root).dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true, cancelable: true }));
  await settle();
  expect(requests).toEqual([]);
  enter(root);
  await settle();
  expect(requests).toEqual([{ text: f.texts.buses }]);
});

test.each([
  ['service_unavailable', new ApiError(503, 'service_unavailable'), 'CrowdTrust is busy right now. Your text is kept. Try again in a moment.'],
  ['rate_limited', new ApiError(429, 'rate_limited', null, 60), 'Too many checks in a short time. Try again in a minute.'],
  ['network', new ApiError(0, 'network'), 'Can’t reach CrowdTrust. Your text is kept. Check your connection, then try again.'],
  ['unknown', new ApiError(200, 'unknown'), 'This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.'],
  ['a code this version doesn’t map', new ApiError(409, 'already_running'), 'This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.'],
  ['an error that isn’t the API’s', new TypeError('x is undefined'), 'This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.'],
])('%s keeps the text in the box with Try again (20, 20b, 20d, 20e)', async (_, error, message) => {
  const { panel, root } = setup(() => Promise.reject(error));
  panel.checkText(f.texts.buses);
  await settle();
  expect(text(root, '.ct-alert')).toBe(message);
  expect(box(root).value).toBe(f.texts.buses);
  expect(button(root).textContent).toBe('Try again');
  expect(button(root).type).toBe('submit');
  expect(root.querySelector('.ct-intro')).toBeNull();
});

test.each([
  ['deleted', 'Couldn’t read this post', 'It may have been deleted.', 'Paste the text instead'],
  ['unavailable', 'Couldn’t read this post', 'X didn’t respond. Check again in a moment.', 'Paste the text instead'],
  ['unsupported_link', 'Can’t use this link', 'CrowdTrust reads links to posts on X, not short links (t.co) or other sites.', 'Paste the post’s own link, or its text'],
] as const)('a link that can’t be read (%s) stays in the box, under its label (04, 04b, 04d)', async (reason, title, body, label) => {
  const link = reason === 'unsupported_link' ? f.urls.shortLink : f.urls.unreadable;
  const { panel, root } = setup(() => Promise.reject(new ApiError(422, 'post_unreadable', reason)));
  panel.checkText(link);
  await settle();
  expect(text(root, '.ct-message__title')).toBe(title);
  expect(text(root, '.ct-message__body')).toBe(body);
  expect(text(root, 'label[for="paste"]')).toBe(label);
  expect(box(root).value).toBe(link);
  expect(button(root).textContent).toBe('Check');
});

test('a private post gets no paste box; Check another post opens 01 (04c)', async () => {
  const { panel, root } = setup(() => Promise.reject(new ApiError(422, 'post_unreadable', 'private')));
  panel.checkText(f.urls.private);
  await settle();
  expect(text(root, '.ct-message__title')).toBe('This post is private');
  expect(text(root, '.ct-message__body')).toBe('CrowdTrust reads public posts only, so it can’t check this one.');
  expect(root.querySelector('textarea')).toBeNull();
  root.querySelector<HTMLButtonElement>('.ct-message .ct-button')!.click();
  expect(text(root, 'h1')).toBe('New check');
  expect(box(root).value).toBe('');
  expect(document.activeElement).toBe(box(root));
});

test.each([null, 'blocked'])('an unreadable reason this version doesn’t know (%s) offers the least: 04c’s layout, Couldn’t read this post', async (reason) => {
  const { panel, root } = setup(() => Promise.reject(new ApiError(422, 'post_unreadable', reason as never)));
  panel.checkText(f.urls.private);
  await settle();
  expect(text(root, '.ct-message__title')).toBe('Couldn’t read this post');
  expect(text(root, '.ct-message__body')).toBe('CrowdTrust reads public posts only, so it can’t check this one.');
  expect(root.querySelector('textarea')).toBeNull();
  expect(text(root, '.ct-message .ct-button')).toBe('Check another post');
});

test('when X didn’t respond, Check tries the link again (04b)', async () => {
  const { panel, root, requests } = setup(() => Promise.reject(new ApiError(422, 'post_unreadable', 'unavailable')));
  panel.checkText(f.urls.unavailable);
  await settle();
  enter(root);
  await settle();
  expect(requests).toEqual([{ url: f.urls.unavailable }, { url: f.urls.unavailable }]);
});

test('Cancel returns to the paste box with the text kept', async () => {
  const { panel, root } = setup((_, signal) => new Promise((_, reject) => signal?.addEventListener('abort', () => reject(new ApiError(0, 'aborted')))));
  panel.checkText(f.texts.buses);
  root.querySelector<HTMLButtonElement>('#checking-cancel')!.click();
  await settle();
  expect(box(root).value).toBe(f.texts.buses);
  expect(root.querySelector('.ct-alert')).toBeNull();
});

test('Check anyway sends override_gate (FR-RG-5)', async () => {
  const { panel, root, requests } = setup(async (req) => (req.override_gate ? f.pasted13() : f.c13()));
  panel.checkText(f.urls.c);
  await settle();
  expect(text(root, 'h1')).toBe('No checkable claim');
  root.querySelector<HTMLButtonElement>('.ct-message .ct-button')!.click();
  await settle();
  expect(requests[1]).toEqual({ url: f.urls.c, override_gate: true });
});

test.each([
  ['a post, by its link', () => f.c13(), { url: f.urls.c, override_gate: true }],
  ['a pasted text, by its text', () => ({ ...f.c13(), post: f.pasted13().post }), { text: f.texts.buses, override_gate: true }],
])('Check anyway on a result the panel was handed, not one it checked, checks %s (the website’s result page)', async (_, shown, request) => {
  const { panel, root, requests } = setup(async () => f.c13Anyway());
  await panel.showResult(shown());
  expect(text(root, 'h1')).toBe('No checkable claim');
  root.querySelector<HTMLButtonElement>('.ct-message .ct-button')!.click();
  await settle();
  expect(requests).toEqual([request]);
  expect(text(root, '#verdict-title')).toBe('Trust Index 52 out of 100: Uncertain');
});

test('an empty box says what to paste, and nothing is sent (01b)', () => {
  const { panel, root, requests } = setup(async () => f.b13());
  panel.checkText('   ');
  expect(requests).toEqual([]);
  expect(text(root, '#paste-error')).toBe('Nothing to check yet. Paste a link to a post, or the text itself.');
  expect(box(root).getAttribute('aria-invalid')).toBe('true');
  expect(box(root).getAttribute('aria-describedby')).toBe('paste-error paste-note paste-keys');
  expect(button(root).textContent).toBe('Check');
  expect(document.activeElement).toBe(box(root));
});

test('editing the box clears the message about it, and keeps the line under it (01b, 01c)', () => {
  const { panel, root } = setup(async () => f.pasted13());
  panel.checkText(f.texts.article);
  expect(text(root, '#paste-error')).toBe('Over 5,000 characters. Paste just the part that makes the claim.');
  expect(box(root).value).toBe(f.texts.article);
  type(root, f.texts.buses);
  expect(root.querySelector('#paste-error')).toBeNull();
  expect(box(root).hasAttribute('aria-invalid')).toBe(false);
  expect(box(root).getAttribute('aria-describedby')).toBe('paste-note paste-keys');
});

test('a post that can’t be checked offers Check another post and no Try again (20c)', async () => {
  const { panel, root, requests } = setup(() => Promise.reject(new ApiError(422, 'check_failed')));
  panel.checkText(f.texts.buses);
  await settle();
  expect(text(root, '.ct-alert')).toBe('CrowdTrust can’t check this post. The service is working, so trying again won’t help. Change the text, or check another post.');
  expect(box(root).value).toBe(f.texts.buses);
  expect(button(root).textContent).toBe('Check another post');
  expect(button(root).type).toBe('button');
  enter(root);
  await settle();
  expect(requests).toHaveLength(1);
  button(root).click();
  expect(text(root, 'h1')).toBe('New check');
  expect(box(root).value).toBe('');
  expect(root.querySelector('.ct-alert')).toBeNull();
  expect(document.activeElement).toBe(box(root));
});

test('changed, the text is another post: the alert goes and the button is Check (20c)', async () => {
  const { panel, root, requests } = setup((req) => (req.text === f.texts.buses ? Promise.reject(new ApiError(422, 'check_failed')) : Promise.resolve(f.pasted13())));
  panel.checkText(f.texts.buses);
  await settle();
  type(root, f.texts.buses);
  expect(button(root).textContent).toBe('Check another post');
  type(root, `${f.texts.buses} Really.`);
  expect(root.querySelector('.ct-alert')).toBeNull();
  expect(button(root).textContent).toBe('Check');
  expect(button(root).type).toBe('submit');
  enter(root);
  await settle();
  expect(requests.at(-1)).toEqual({ text: `${f.texts.buses} Really.` });
  expect(text(root, '#verdict-title')).toBe('Trust Index 54 out of 100: Uncertain');
});

test('after a link there is no text to change, so 20c’s alert ends at “won’t help.”', async () => {
  const { panel, root } = setup(() => Promise.reject(new ApiError(422, 'check_failed')));
  panel.checkText(f.urls.b);
  await settle();
  expect(text(root, '.ct-alert')).toBe('CrowdTrust can’t check this post. The service is working, so trying again won’t help.');
  expect(box(root).value).toBe(f.urls.b);
});

test('a result this version can’t draw (an unknown band) gives 20e, with the text kept', async () => {
  const strange = { ...f.b13(), score: { ...f.b13().score!, band: 'mostly_real' as never } };
  const { panel, root, results } = setup(async () => strange);
  panel.checkText(f.urls.b);
  await settle();
  expect(text(root, '.ct-alert')).toBe('This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.');
  expect(box(root).value).toBe(f.urls.b);
  expect(results.at(-1)).toBeNull();
});

test('a stored result this version can’t draw gives 20e with the post’s link (19c)', async () => {
  const strange = { ...f.b13(), score: { ...f.b13().score!, basis: 'crowd' as never } };
  const { panel, root } = setup(async () => f.b13(), { getPost: async () => strange });
  await panel.openPost(f.ids.b);
  expect(text(root, '.ct-alert')).toBe('This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.');
  expect(box(root).value).toBe(f.urls.b);
});

test('a row of Your votes without a connection says so (20d)', async () => {
  const { panel, root } = setup(async () => f.b13(), { getPost: () => Promise.reject(new ApiError(0, 'network')) });
  await panel.openPost(f.ids.b);
  expect(text(root, '.ct-status__key')).toBe('Can’t reach CrowdTrust.');
});

test('details this version doesn’t know are left out: a weight level, a cause in the history', async () => {
  const d = f.d13();
  const { panel, root } = setup(async () => ({ ...d, crowd: { ...d.crowd!, weight_level: 'very_high' as never } }));
  panel.checkText(f.urls.d);
  await settle();
  const voters = Array.from(root.querySelectorAll('.ct-reason')).at(-1)!;
  expect(voters.querySelector('.ct-reason__name')?.textContent).toBe('Voters');
  expect(voters.querySelector('.ct-reason__later')?.textContent).toBe('Shown after you vote');

  const reviewed = { ...f.history.b14, entries: [{ ...f.history.b14.entries[0]!, cause: 'reviewed' as never }, ...f.history.b14.entries.slice(1)] };
  const { panel: p2, root: r2 } = setup(async () => f.b14(), { host: { api: { check: async () => ({ result: f.b14(), fromCache: false }), getHistory: async () => reviewed } as unknown as Api } });
  p2.checkText(f.urls.b);
  await settle();
  r2.querySelector<HTMLAnchorElement>('.ct-links a:last-child')!.click();
  await settle();
  expect(Array.from(r2.querySelectorAll('.ct-history__cause'), (c) => c.textContent)).toEqual(['Voters', 'First checked']);
});

test('the band word follows the score without its fact-check, and is left out when missing (07)', async () => {
  const { panel, root } = setup(async () => f.a13());
  panel.checkText(f.urls.a);
  await settle();
  expect(text(root, '.ct-without')).toBe('Without the fact-check, it would be 21 (Fake).');
  const score = { ...f.a13().score! };
  delete (score as Partial<typeof score>).blended_band;
  const { panel: p2, root: r2 } = setup(async () => ({ ...f.a13(), score }));
  p2.checkText(f.urls.a);
  await settle();
  expect(text(r2, '.ct-without')).toBe('Without the fact-check, it would be 21.');
});

test('the author’s record removed at the author’s request keeps its row, with “removed” and 0 (09e, 09f)', async () => {
  const { panel, root } = setup(async () => f.b12Removed(), { host: { api: { check: async () => ({ result: f.b12Removed(), fromCache: false }), getHistory: async () => f.history.b12Removed } as unknown as Api } });
  panel.checkText(f.urls.b);
  await settle();
  const author = root.querySelector('.ct-reason')!;
  expect(author.querySelector('.ct-reason__name')?.firstChild?.textContent).toBe('Author’s record');
  expect(author.querySelector('.ct-reason__sub')?.textContent).toBe('removed');
  expect(author.querySelector('.ct-reason__value')?.textContent).toBe('0');
  root.querySelector<HTMLAnchorElement>('.ct-links a:first-child')!.click();
  await settle();
  expect(text(root, '.ct-ledger__row:nth-child(2) .ct-ledger__text')).toBe('Removed at the author’s request, so it isn’t scored.');
});

const WEBSITE_LABEL = 'The account belongs to the organisation behind samplecity.example, a website rated 80 out of 100.';

/**
 * Sample B on 12 Oct, had the table of organisation accounts listed its author (system design B.1): the website adds
 * `effect` points to the model score, and so to the Trust Index; `voted`, after the reader's vote, whose voters add 3.
 */
function withWebsite(effect: number, voted = false): Result {
  const b = f.b12();
  const [source, content] = b.reasons!.items;
  const m = b.machine!.m + effect;
  const trust = voted ? m + 3 : m;
  const crowd = voted ? [{ factor: 'crowd', effect: 3, label: 'Most weighted votes say Real.' } as const] : [];
  return {
    ...b,
    score: { ...b.score!, trust_index: trust, blended_index: trust },
    reasons: { baseline: 50, items: [source!, { factor: 'website', effect, label: WEBSITE_LABEL }, content!, ...crowd] },
    machine: { ...b.machine!, m, website_rating: 80 },
    crowd: voted ? f.b13Voted().crowd : b.crowd,
  };
}

/** A value as the panel shows it, with U+2212 for minus, as a number. */
const pointsOf = (value: string | null | undefined) => Number(value?.replace('−', '-'));

const reasonRows = (root: Element) => Array.from(root.querySelectorAll('.ct-reasons .ct-reason'));
const ledgerHeads = (root: Element) => Array.from(root.querySelectorAll('.ct-ledger__head'), (head) => [head.firstChild?.textContent, head.querySelector('.ct-ledger__value')?.textContent ?? null]);

test.each([
  ['before anyone votes', false, ['−6', '+3', '+4', '0']],
  ['after the reader’s vote', true, ['−6', '+3', '+4', '+3']],
] as const)('a website item has its line between the author’s record and the post text, and the lines add up to the Trust Index minus 50, %s (4.1.6.2)', async (_, voted, values) => {
  const { panel, root } = setup(async () => f.b13());
  await panel.showResult(withWebsite(3, voted));
  const rows = reasonRows(root);
  expect(rows.map((row) => row.querySelector('.ct-reason__name')?.firstChild?.textContent)).toEqual(['Author’s record', 'Website', 'Post text', 'Voters']);
  expect(rows.map((row) => row.querySelector('.ct-reason__value')?.textContent)).toEqual(values);
  expect(values.reduce((sum, value) => sum + pointsOf(value), 0)).toBe(Number(text(root, '.ct-verdict__num')) - 50);
});

test('the bars share one scale, the largest effect, the website’s included', async () => {
  const { panel, root } = setup(async () => f.b13());
  await panel.showResult(withWebsite(12));
  // 12 points is the longest bar, 40 px; 6 points is 20 px and 4 points 13 px. The voters' 0 has no bar.
  const widths = reasonRows(root).map((row) => row.querySelector<HTMLElement>('.ct-reason__fill')?.style.width ?? null);
  expect(widths).toEqual(['20px', '40px', '13px', null]);
});

test('How this score was built has the website’s row between the author’s record and the post text, its sentence the item’s label', async () => {
  const { panel, root } = setup(async () => f.b13());
  await panel.showResult(withWebsite(3));
  root.querySelector<HTMLAnchorElement>('.ct-links a:first-child')!.click();
  await settle();
  const heads = ledgerHeads(root);
  expect(heads.slice(0, 5)).toEqual([
    ['Starting point', '50'],
    ['Author’s record', '−6'],
    ['Website', '+3'],
    ['Post text', '+4'],
    ['Model score', '51'],
  ]);
  expect(text(root, '.ct-ledger__row:nth-child(3) .ct-ledger__text')).toBe(WEBSITE_LABEL);
  // From the starting point the three rows reach the model score, and with the voters' 0 the Trust Index.
  expect(heads.slice(1, 4).reduce((sum, [, value]) => sum + pointsOf(value), 50)).toBe(51);
  expect(heads.at(-1)).toEqual(['Trust Index', '51']);
});

test.each([
  ['an author the table doesn’t list', () => f.b13(), ['Author’s record', 'Post text', 'Voters']],
  ['a removed author', () => f.b12Removed(), ['Author’s record', 'Post text', 'Voters']],
  ['pasted text', () => f.pasted13(), ['Post text', 'Voters']],
] as const)('without a website item there is no Website line: %s', async (_, result, names) => {
  const { panel, root } = setup(async () => f.b13());
  await panel.showResult(result());
  expect(reasonRows(root).map((row) => row.querySelector('.ct-reason__name')?.firstChild?.textContent)).toEqual(names);
  root.querySelector<HTMLAnchorElement>('.ct-links a:first-child')!.click();
  await settle();
  expect(ledgerHeads(root).map(([name]) => name).slice(0, 4)).toEqual(['Starting point', 'Author’s record', 'Post text', 'Model score']);
});

test('daily rechecks ended: only the status line changes, and voting stays open (12c)', async () => {
  const { panel, root } = setup(async () => f.d13Nov());
  panel.checkText(f.urls.d);
  await settle();
  expect(text(root, '.ct-act .ct-status')).toBe('No fact-check found. Daily rechecks ended on 12 Nov 2026.');
  expect(root.querySelector('.ct-vote')).not.toBeNull();
});

test('daily rechecks ended without one search that worked: no search is promised any more (12c, not 12b)', async () => {
  const ended = f.d13Nov();
  const { panel, root } = setup(async () => ({ ...ended, fact_check: { ...ended.fact_check!, searched: false, last_searched_at: null } }));
  panel.checkText(f.urls.d);
  await settle();
  expect(text(root, '.ct-act .ct-status')).toBe('No fact-check found. Daily rechecks ended on 12 Nov 2026.');
  root.querySelector<HTMLAnchorElement>('.ct-links a:first-child')!.click();
  await settle();
  const row = Array.from(root.querySelectorAll('.ct-ledger__row'), (r) => r.textContent).find((r) => r?.startsWith('Fact-check'));
  expect(row).toBe('Fact-checknone yetRechecked daily until 12 Nov 2026.');
});

const statusLines = (root: Element) => Array.from(root.querySelectorAll('.ct-act .ct-status'), (line) => line.textContent);

test('the day of a correction: no vote buttons, and the line says when voting reopens (system design 4.2.5)', async () => {
  const { panel, root } = setup(async () => f.b14Corrected());
  panel.checkText(f.urls.b);
  await settle();
  expect(text(root, '#verdict-title')).toBe('Trust Index 51 out of 100: Uncertain');
  expect(root.querySelector('.ct-vote')).toBeNull();
  expect(statusLines(root)).toEqual(['Fact-check removed. Voting reopens on 15 Oct 2026.']);
  expect(text(root, '.ct-act .ct-status__key')).toBe('Fact-check removed.');
  expect(text(root, '.ct-act .ct-nowrap')).toBe('15 Oct 2026.');
});

test('a reader who voted before the correction keeps the line about the vote', async () => {
  const paused = f.b14Corrected(true);
  const crowd = { ...f.b13Voted().crowd, cannot_vote_reason: 'voting_paused' as const, voting_reopens_on: '2026-10-15' };
  const { panel, root } = setup(async () => ({ ...paused, crowd }));
  panel.checkText(f.urls.b);
  await settle();
  expect(root.querySelector('.ct-vote')).toBeNull();
  expect(statusLines(root)).toEqual(['You voted Real.', 'Fact-check removed. Voting reopens on 15 Oct 2026.']);
});

test('a pause without its day still offers no vote', async () => {
  const paused = f.b14Corrected();
  const { panel, root } = setup(async () => ({ ...paused, crowd: { ...paused.crowd!, voting_reopens_on: null } }));
  panel.checkText(f.urls.b);
  await settle();
  expect(root.querySelector('.ct-vote')).toBeNull();
  expect(statusLines(root)).toEqual(['Fact-check removed. Voting is paused for now.']);
});

test('after a correction the change line and the history name it', async () => {
  const seen = new Map<string, number>([[f.ids.b, 10]]);
  const store: LastSeen = { get: async (id) => seen.get(id) ?? null, set: async (id, s) => void seen.set(id, s) };
  const api = { check: async () => ({ result: f.b14Corrected(), fromCache: false }), getHistory: async () => f.history.b14Corrected } as unknown as Api;
  const { panel, root } = setup(async () => f.b14Corrected(), { lastSeen: store, host: { api } });
  panel.checkText(f.urls.b);
  await settle();
  await settle();
  expect(text(root, '.ct-verdict__change')).toBe('Changed from 10 on 14 Oct 2026: fact-check removed.');
  root.querySelector<HTMLAnchorElement>('.ct-links a:last-child')!.click();
  await settle();
  expect(Array.from(root.querySelectorAll('.ct-history__cause'), (c) => c.textContent)).toEqual(['Fact-check removed', 'Fact-check published', 'Voters', 'First checked']);
});

test.each([
  ['signed_out', true],
  ['email_not_verified', true],
  ['account_on_hold', false],
])('a reader who can’t vote because of %s is offered the vote buttons: %s', async (reason, offered) => {
  const b = f.b13(true);
  const { panel, root } = setup(async () => ({ ...b, crowd: { ...b.crowd!, can_vote: false, cannot_vote_reason: reason as never } }));
  panel.checkText(f.urls.b);
  await settle();
  expect(root.querySelector('.ct-vote') !== null).toBe(offered);
  // The line above the buttons stays, whatever the reason.
  expect(statusLines(root)).toEqual(['No fact-check yet. Rechecked daily.']);
});

test('a score that changed since last view says so (13)', async () => {
  const seen = new Map<string, number>([[f.ids.b, 51]]);
  const store: LastSeen = { get: async (id) => seen.get(id) ?? null, set: async (id, s) => void seen.set(id, s) };
  const { panel, root } = setup(async () => f.b14(), { lastSeen: store });
  panel.checkText(f.urls.b);
  await settle();
  await settle();
  expect(text(root, '.ct-verdict__change')).toBe('Changed from 51 on 14 Oct 2026: fact-check published.');
  expect(seen.get(f.ids.b)).toBe(10);
});

test('details and history open and Back returns focus to the link', async () => {
  const { panel, root } = setup(async () => f.b14());
  panel.checkText(f.urls.b);
  await settle();
  root.querySelector<HTMLAnchorElement>('.ct-links a:last-child')!.click();
  await settle();
  expect(text(root, '.ct-appbar__title')).toBe('Score history');
  expect(root.querySelectorAll('.ct-history__item')).toHaveLength(3);
  root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
  expect(document.activeElement?.textContent).toBe('Score history');
});

test('a result updated under Details is the one Back shows; one for another post is dropped', async () => {
  const { panel, root } = setup(async () => f.b13());
  panel.checkText(f.urls.b);
  await settle();
  root.querySelector<HTMLAnchorElement>('.ct-links a:first-child')!.click();
  await settle();
  expect(panel.current.kind).toBe('details');
  panel.update(f.b13(true));
  panel.update(f.a13());
  expect(panel.current.kind).toBe('details');
  expect(panel.currentResult).toEqual(f.b13(true));
  root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
  const view = panel.current;
  expect(view.kind === 'result' && view.result).toEqual(f.b13(true));
  expect(text(root, '#verdict-title')).toBe('Trust Index 51 out of 100: Uncertain');
});

test('a thumb under the explanation is kept, and keeps focus (FR-CL-7)', async () => {
  const data = new Map<string, unknown>();
  const feedback = localFeedback({ get: async (k) => data.get(k), set: async (k, v) => void data.set(k, v) });
  const { panel, root } = setup(async () => f.b13(), { host: { feedback } });
  panel.checkText(f.urls.b);
  await settle();
  root.querySelector<HTMLButtonElement>('.ct-helpful [aria-label="Helpful"]')!.click();
  await settle();
  expect(root.querySelector('.ct-helpful [aria-label="Helpful"]')?.getAttribute('aria-pressed')).toBe('true');
  expect(root.querySelector('.ct-helpful [aria-label="Not helpful"]')?.getAttribute('aria-pressed')).toBe('false');
  expect(text(root, '.ct-helpful [role="status"]')).toBe('Feedback sent.');
  expect(document.activeElement).toBe(root.querySelector('.ct-helpful [aria-pressed="true"]'));
  expect(data.get(`helpful:${f.ids.b}`)).toBe(true);
  root.querySelector<HTMLButtonElement>('.ct-helpful [aria-label="Not helpful"]')!.click();
  await settle();
  expect(data.get(`helpful:${f.ids.b}`)).toBe(false);
  expect(root.querySelector('.ct-helpful [aria-label="Not helpful"] path')?.getAttribute('transform')).toBe('rotate(180 480 -480)');
});

test('an answer given before shows as pressed when the result opens again', async () => {
  const feedback = localFeedback({ get: async (k) => (k === `helpful:${f.ids.b}` ? false : undefined), set: async () => {} });
  const { panel, root } = setup(async () => f.b13(), { host: { feedback } });
  panel.checkText(f.urls.b);
  await settle();
  expect(root.querySelector('.ct-helpful [aria-label="Not helpful"]')?.getAttribute('aria-pressed')).toBe('true');
});

test.each([
  ['the privacy policy', '.ct-account__links li:last-child a', '/privacy', 'Privacy, opens in a new tab'],
  ['How your vote is weighted', '.ct-weight a', '/how#evidence', 'How your vote is weighted, opens in a new tab'],
])('the account page opens %s in a new tab (19)', (_, sel, href, name) => {
  const { panel, root } = setup(async () => f.b13());
  panel.showAccount('sample.reader@example.com', 'password');
  const a = root.querySelector<HTMLAnchorElement>(sel)!;
  expect([a.getAttribute('href'), a.target, a.rel, a.textContent]).toEqual([href, '_blank', 'noopener', name]);
});

test('Clear data on this device says it is done where its button was (19d)', async () => {
  let cleared = 0;
  const account = { myVotes: () => {}, signOut: () => {}, delete: () => {}, clearData: async () => void cleared++ };
  const { panel, root } = setup(async () => f.b13(), { host: { account } });
  panel.showAccount('sample.reader@example.com', 'password');
  expect(text(root, '.ct-account .ct-button--text')).toBe('Clear data on this device');
  root.querySelector<HTMLButtonElement>('.ct-account .ct-button--text')!.click();
  await settle();
  expect(cleared).toBe(1);
  expect(text(root, '.ct-account__done')).toBe('Data on this device cleared.');
  expect(root.querySelectorAll('.ct-account .ct-button--text')).toHaveLength(1);
});

// The panel accepts only the current request, and the same post again is the check on its way (4.1.3, 4.3.2, B.5).
describe('a check submitted while one runs', () => {
  const ID = '1845000000000000000';
  const LINK = `https://x.com/sample_city_news/status/${ID}`;
  const input = (request: CheckRequest): CheckInput => ({ request, draft: { handle: null, date: null, text: request.url ?? request.text ?? '', pasted: false } });

  /** Every check waits to be answered or refused by the test; a signal that is aborted refuses it, as the client does. */
  function waiting(options: Options = {}) {
    const checks: { answer(result: Result): void; refuse(error: unknown): void; signal?: AbortSignal }[] = [];
    const s = setup(
      (_, signal) =>
        new Promise<Result>((answer, refuse) => {
          checks.push({ answer, refuse, signal });
          signal?.addEventListener('abort', () => refuse(new ApiError(0, 'aborted')));
        }),
      options,
    );
    return { ...s, checks };
  }

  test.each([
    ['the same link', LINK, LINK],
    ['twitter.com', LINK, `https://twitter.com/sample_city_news/status/${ID}`],
    ['www.', LINK, `https://www.x.com/sample_city_news/status/${ID}`],
    ['mobile.', LINK, `https://mobile.twitter.com/sample_city_news/status/${ID}`],
    ['http and capitals', LINK, `HTTP://X.com/sample_city_news/status/${ID}`],
    ['a query', LINK, `${LINK}?s=20&t=abc`],
    ['a fragment', LINK, `${LINK}#m`],
    ['a photo of it', LINK, `${LINK}/photo/1`],
    ['another handle, which X ignores', LINK, `https://x.com/i/status/${ID}`],
    ['space around it', LINK, ` ${LINK} `],
    ['the same link to another site', 'https://example.com/a', 'https://example.com/a'],
    ['that link with space around it', 'https://example.com/a', ' https://example.com/a\n'],
  ])('the same post by its link (%s) sends nothing and leaves the screen as it is', async (_, first, second) => {
    const { panel, root, checks, requests, results } = waiting();
    void panel.run(input({ url: first }));
    const screen = root.firstElementChild;
    await panel.run(input({ url: second, page_text: 'What the page shows.' }));
    expect(requests).toEqual([{ url: first }]);
    expect(checks[0]!.signal?.aborted).toBe(false);
    expect(root.firstElementChild).toBe(screen);
    expect(results).toEqual([null]);
    checks[0]!.answer(f.b13());
    await settle();
    expect(text(root, '#verdict-title')).toBe('Trust Index 51 out of 100: Uncertain');
  });

  test('the same text, as the box sends it, too', async () => {
    const { panel, requests } = waiting();
    panel.checkText(f.texts.buses);
    panel.checkText(`  ${f.texts.buses}\n`);
    await panel.run(input({ text: `${f.texts.buses} ` }));
    expect(requests).toEqual([{ text: f.texts.buses }]);
  });

  test.each<[string, CheckRequest, CheckRequest]>([
    ['another status', { url: LINK }, { url: `${LINK}1` }],
    ['another link', { url: 'https://example.com/a' }, { url: 'https://example.com/b' }],
    ['another text', { text: 'One.' }, { text: 'Two.' }],
    ['a text that reads like the link', { url: LINK }, { text: LINK }],
    ['a text that reads like a link to another site', { url: 'https://example.com/a' }, { text: 'https://example.com/a' }],
    ['a text in other letters', { text: 'One.' }, { text: 'one.' }],
    ['Check anyway', { url: LINK }, { url: LINK, override_gate: true }],
    ['the check without it, after Check anyway', { text: 'One.', override_gate: true }, { text: 'One.', override_gate: false }],
  ])('%s is another check: the one on its way is called off', async (_, first, second) => {
    const { panel, checks, requests } = waiting();
    void panel.run(input(first));
    void panel.run(input(second));
    expect(requests).toEqual([first, second]);
    expect(checks.map((c) => c.signal?.aborted)).toEqual([true, false]);
  });

  test('override_gate left out is override_gate false', async () => {
    const { panel, requests } = waiting();
    void panel.run(input({ url: LINK, override_gate: false }));
    await panel.run(input({ url: LINK }));
    expect(requests).toHaveLength(1);
  });

  test('A, then B: only B is shown, also when A’s answer comes after it', async () => {
    const answers: ((result: Result) => void)[] = [];
    // A service whose answer can't be called off.
    const { panel, root, results } = setup(() => new Promise((answer) => answers.push(answer)));
    void panel.run(input({ url: f.urls.a }));
    void panel.run(input({ url: f.urls.b }));
    answers[1]!(f.b13());
    await settle();
    expect(text(root, '#verdict-title')).toBe('Trust Index 51 out of 100: Uncertain');
    answers[0]!(f.a13());
    await settle();
    expect(text(root, '#verdict-title')).toBe('Trust Index 51 out of 100: Uncertain');
    expect(results.filter(Boolean).map((r) => r!.post.post_id)).toEqual([f.ids.b]);
  });

  test('A’s late answer that can’t be drawn says nothing over B', async () => {
    const answers: ((result: Result) => void)[] = [];
    const { panel, root } = setup(() => new Promise((answer) => answers.push(answer)));
    void panel.run(input({ url: f.urls.a }));
    void panel.run(input({ url: f.urls.b }));
    answers[0]!({ ...f.a13(), score: { ...f.a13().score!, band: 'mostly_fake' as never } });
    await settle();
    expect(text(root, 'h1')).toBe('Checking this post…');
    expect(root.querySelector('.ct-alert')).toBeNull();
  });

  test('A, then B while what A’s result needs is read: only B is shown, and A’s score is not marked as seen', async () => {
    let read!: (score: number | null) => void;
    const seen: string[] = [];
    const lastSeen: LastSeen = { get: (id) => (id === f.ids.a ? new Promise((r) => (read = r)) : Promise.resolve(null)), set: async (id) => void seen.push(id) };
    const { panel, root, checks, results } = waiting({ lastSeen });
    void panel.run(input({ url: f.urls.a }));
    checks[0]!.answer(f.a13());
    await settle();
    void panel.run(input({ url: f.urls.b }));
    read(null);
    await settle();
    expect(text(root, 'h1')).toBe('Checking this post…');
    expect(panel.currentResult).toBeNull();
    checks[1]!.answer(f.b13());
    await settle();
    expect(results.filter(Boolean).map((r) => r!.post.post_id)).toEqual([f.ids.b]);
    expect(seen).toEqual([f.ids.b]);
  });

  test('B, then A again: A is checked anew, and then left to that check', async () => {
    const { panel, requests } = waiting();
    void panel.run(input({ url: f.urls.a }));
    void panel.run(input({ url: f.urls.b }));
    await settle();
    void panel.run(input({ url: f.urls.a }));
    await settle();
    // A's first check and B's have settled by now, aborted: neither ends what A's second holds.
    await panel.run(input({ url: f.urls.a }));
    expect(requests).toEqual([{ url: f.urls.a }, { url: f.urls.b }, { url: f.urls.a }]);
  });

  const again = async (panel: Panel, requests: CheckRequest[]) => {
    void panel.run(input({ url: LINK }));
    await settle();
    return requests.length;
  };

  test.each<[string, (c: { answer(result: Result): void; refuse(error: unknown): void }, s: { panel: Panel; root: Element }) => void]>([
    ['its result', (c) => c.answer(f.b13())],
    ['a result this version can’t draw', (c) => c.answer({ ...f.b13(), score: { ...f.b13().score!, band: 'mostly_real' as never } })],
    ['an error', (c) => c.refuse(new ApiError(503, 'service_unavailable'))],
    ['an error that isn’t the API’s', (c) => c.refuse(new TypeError('x is undefined'))],
    ['a post that can’t be read', (c) => c.refuse(new ApiError(422, 'post_unreadable', 'deleted'))],
    ['Cancel', (_, { root }) => root.querySelector<HTMLButtonElement>('#checking-cancel')!.click()],
    ['a new check', (_, { panel }) => panel.newCheck()],
  ])('after %s the same post is checked again', async (_, settles) => {
    const { panel, root, checks, requests } = waiting();
    void panel.run(input({ url: LINK }));
    settles(checks[0]!, { panel, root });
    await settle();
    expect(await again(panel, requests)).toBe(2);
  });

  test.each<[string, (s: { panel: Panel; root: Element }) => void]>([
    ['Cancel', ({ root }) => root.querySelector<HTMLButtonElement>('#checking-cancel')!.click()],
    ['a new check', ({ panel }) => panel.newCheck()],
  ])('after %s it is checked again at once, though the old request has not ended yet', async (_, stop) => {
    const { panel, root, requests } = setup(() => new Promise(() => {}));
    void panel.run(input({ url: LINK }));
    stop({ panel, root });
    expect(await again(panel, requests)).toBe(2);
  });

  test('until the result is drawn it is still that check; a host that throws at it doesn’t end the checks', async () => {
    let throws = true;
    const onResult = (result: Result | null) => {
      if (result && throws) throw new Error('host');
    };
    const { panel, root, checks, requests } = waiting({ host: { onResult } });
    void panel.run(input({ url: LINK }));
    checks[0]!.answer(f.b13());
    await panel.run(input({ url: LINK }));
    expect(requests).toHaveLength(1);
    await settle();
    expect(text(root, '.ct-alert')).toContain('This version can’t show the answer.');
    throws = false;
    expect(await again(panel, requests)).toBe(2);
  });

  test('a throw while the checking screen is drawn, before anything is sent, too', async () => {
    let throws = true;
    const onResult = () => {
      if (throws) throw new Error('host');
    };
    const { panel, requests } = setup(async () => f.b13(), { host: { onResult } });
    await expect(panel.run(input({ url: LINK }))).rejects.toThrow('host');
    expect(requests).toEqual([]);
    throws = false;
    expect(await again(panel, requests)).toBe(1);
  });
});

describe('a row of Your votes whose post comes late', () => {
  function opened(getPost: Options['getPost'], lastSeen?: LastSeen) {
    const s = setup(async () => f.b13(), { getPost, lastSeen });
    s.panel.showAccount('sample.reader@example.com', 'google');
    s.panel.showVotes(f.myVotes());
    return s;
  }
  const title = (root: Element) => text(root, '.ct-appbar__title');

  test('is drawn while the list is open', async () => {
    const { panel } = opened(async () => f.a13());
    await panel.openPost(f.ids.a);
    expect(panel.currentResult).toEqual(f.a13());
    expect(panel.current.kind).toBe('result');
  });

  test.each([
    ['the post', (answer: () => void) => answer(), undefined],
    ['its error', undefined, (refuse: () => void) => refuse()],
  ])('once the reader has gone back, %s is dropped', async (_, answers, refuses) => {
    let answer!: () => void;
    let refuse!: () => void;
    const { panel, root, results } = opened(
      () =>
        new Promise<Result>((resolve, reject) => {
          answer = () => resolve(f.a13());
          refuse = () => reject(new ApiError(503, 'service_unavailable'));
        }),
    );
    const open = panel.openPost(f.ids.a);
    root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
    answers?.(answer);
    refuses?.(refuse);
    await open;
    expect(title(root)).toBe('Account');
    expect(panel.currentResult).toBeNull();
    expect(results).toEqual([]);
  });

  test('dropped also while what its result needs is read', async () => {
    let read!: (score: number | null) => void;
    const { panel, root, results } = opened(async () => f.a13(), { get: () => new Promise((r) => (read = r)), set: async () => {} });
    const open = panel.openPost(f.ids.a);
    await settle();
    root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
    read(null);
    await open;
    expect(title(root)).toBe('Account');
    expect(results).toEqual([]);
    // The list's page was not taken from under the reader: Back goes on.
    root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
    expect(text(root, 'h1')).toBe('New check');
  });

  test('once the reader has gone back, one this version can’t draw says nothing over the account page', async () => {
    let answer!: (result: Result) => void;
    const { panel, root } = opened(() => new Promise((r) => (answer = r)));
    const open = panel.openPost(f.ids.a);
    root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
    answer({ ...f.a13(), score: { ...f.a13().score!, band: 'mostly_fake' as never } });
    await open;
    expect(title(root)).toBe('Account');
  });

  /** Every row's post waits to be answered or refused by the test. */
  function rows() {
    const asked: { id: string; answer(result: Result): void; refuse(error: unknown): void; signal?: AbortSignal }[] = [];
    const s = opened((id, o) => new Promise((answer, refuse) => asked.push({ id, answer, refuse, signal: o?.signal })));
    return { ...s, asked };
  }

  test.each<[string, (row: { answer(result: Result): void; refuse(error: unknown): void }) => void]>([
    ['answered', (row) => row.answer(f.a13())],
    ['answered with what this version can’t draw', (row) => row.answer({ ...f.a13(), score: { ...f.a13().score!, band: 'mostly_fake' as never } })],
    ['refused', (row) => row.refuse(new ApiError(503, 'service_unavailable'))],
  ])('two rows tapped: the last one is shown, also when the first is %s first', async (_, settles) => {
    const { panel, root, asked, results } = rows();
    void panel.openPost(f.ids.a);
    void panel.openPost(f.ids.b);
    expect(asked.map((row) => row.signal?.aborted)).toEqual([true, false]);
    settles(asked[0]!);
    await settle();
    expect(title(root)).toBe('Your votes');
    asked[1]!.answer(f.b13());
    await settle();
    expect(results.filter(Boolean).map((r) => r!.post.post_id)).toEqual([f.ids.b]);
  });

  test.each<[string, (panel: Panel) => void]>([
    ['a check', (panel) => panel.checkText(f.urls.b)],
    ['a new check', (panel) => panel.newCheck()],
  ])('%s ends the read of a row', async (_, next) => {
    const { panel, asked } = rows();
    void panel.openPost(f.ids.a);
    next(panel);
    expect(asked[0]!.signal?.aborted).toBe(true);
  });

  test('Score history is the one of the post opened, not of the post before it', async () => {
    const getHistory = vi.fn(async () => f.history.b14);
    const { panel, root } = setup(async () => f.a13(), { host: { api: { check: async () => ({ result: f.a13(), fromCache: false }), getHistory, getPost: async () => f.b13() } as unknown as Api } });
    const history = async () => {
      root.querySelector<HTMLAnchorElement>('.ct-links a:last-child')!.click();
      await settle();
      expect(title(root)).toBe('Score history');
    };
    panel.checkText(f.urls.a);
    await settle();
    await history();
    await panel.openPost(f.ids.b);
    await history();
    expect(getHistory.mock.calls).toEqual([[f.ids.a], [f.ids.b]]);
  });

  test('the result the list was opened over is gone: one updated under Details is the one Back shows', async () => {
    const { panel, root } = setup(async () => f.a13(), { getPost: async () => f.b13() });
    panel.checkText(f.urls.a);
    await settle();
    panel.showAccount('sample.reader@example.com', 'google');
    panel.showVotes(f.myVotes());
    await panel.openPost(f.ids.b);
    root.querySelector<HTMLAnchorElement>('.ct-links a:first-child')!.click();
    await settle();
    expect(panel.current.kind).toBe('details');
    panel.update(f.b13(true));
    root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
    const view = panel.current;
    expect(view.kind === 'result' && view.result).toEqual(f.b13(true));
  });
});

test('the history read for the change line (13) is the one Score history shows: it is read once', async () => {
  const getHistory = vi.fn(async () => f.history.b14);
  const { panel, root } = setup(async () => f.b14(), {
    lastSeen: { get: async () => 51, set: async () => {} },
    host: { api: { check: async () => ({ result: f.b14(), fromCache: false }), getHistory } as unknown as Api },
  });
  panel.checkText(f.urls.b);
  await settle();
  root.querySelector<HTMLAnchorElement>('.ct-links a:last-child')!.click();
  await settle();
  expect(text(root, '.ct-appbar__title')).toBe('Score history');
  expect(getHistory).toHaveBeenCalledTimes(1);
});

test('a score that can’t be stored as seen doesn’t keep the result from the reader', async () => {
  const { panel, root } = setup(async () => f.b13(), { lastSeen: { get: async () => null, set: () => Promise.reject(new Error('storage')) } });
  panel.checkText(f.urls.b);
  await settle();
  expect(text(root, '#verdict-title')).toBe('Trust Index 51 out of 100: Uncertain');
});

test('an update with another post’s answer that this version can’t draw says nothing over the open one; its own gives 20e', async () => {
  const { panel, root } = setup(async () => f.b13());
  await panel.showResult(f.b13());
  const screen = root.firstElementChild;
  panel.update({ ...f.a13(), score: { ...f.a13().score!, band: 'mostly_fake' as never } });
  expect(root.firstElementChild).toBe(screen);
  panel.update({ ...f.b13(), post: undefined as never });
  expect(text(root, '.ct-alert')).toContain('This version can’t show the answer.');
  await panel.showResult(f.b13());
  panel.update({ ...f.b13(), score: { ...f.b13().score!, band: 'mostly_fake' as never } });
  expect(text(root, '.ct-alert')).toContain('This version can’t show the answer.');
});

// The checking screen has the Menu, and the Menu leads to Your votes: the row tapped there is the current request (4.1.3).
describe('a row of Your votes tapped while a check runs', () => {
  const input = (url: string): CheckInput => ({ request: { url }, draft: { handle: null, date: null, text: url, pasted: false } });

  function checkingA() {
    const checks: { answer(result: Result): void; refuse(error: unknown): void; signal?: AbortSignal }[] = [];
    const posts: { answer(result: Result): void; refuse(error: unknown): void }[] = [];
    // A service whose answers can't be called off.
    const s = setup((_, signal) => new Promise((answer, refuse) => checks.push({ answer, refuse, signal })), {
      getPost: () => new Promise((answer, refuse) => posts.push({ answer, refuse })),
    });
    void s.panel.run(input(f.urls.a));
    s.panel.showAccount('sample.reader@example.com', 'google');
    s.panel.showVotes(f.myVotes());
    const open = s.panel.openPost(f.ids.b);
    return { ...s, checks, posts, open };
  }
  const back = (root: Element) => root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
  const title = (root: Element) => text(root, '.ct-appbar__title');
  const VERDICT_B = 'Trust Index 51 out of 100: Uncertain';

  test('the check is called off at the tap, and its answer is not drawn over the list, nor over the post', async () => {
    const { root, checks, posts, open, results } = checkingA();
    expect(checks[0]!.signal?.aborted).toBe(true);
    checks[0]!.answer(f.a13());
    await settle();
    expect(title(root)).toBe('Your votes');
    posts[0]!.answer(f.b13());
    await open;
    expect(text(root, '#verdict-title')).toBe(VERDICT_B);
    expect(results.filter(Boolean).map((r) => r!.post.post_id)).toEqual([f.ids.b]);
  });

  test.each<[string, (check: { answer(result: Result): void; refuse(error: unknown): void }) => void]>([
    ['answer', (check) => check.answer(f.a13())],
    ['failure', (check) => check.refuse(new ApiError(503, 'service_unavailable'))],
  ])('the check’s late %s leaves the post that was opened', async (_, settles) => {
    const { root, checks, posts, open } = checkingA();
    posts[0]!.answer(f.b13());
    await open;
    settles(checks[0]!);
    await settle();
    expect(text(root, '#verdict-title')).toBe(VERDICT_B);
  });

  test('with the post open, the post that was checked is checked anew when it is tapped', async () => {
    const { panel, root, posts, open, requests } = checkingA();
    posts[0]!.answer(f.b13());
    await open;
    void panel.run(input(f.urls.a));
    expect(requests).toEqual([{ url: f.urls.a }, { url: f.urls.a }]);
    expect(text(root, 'h1')).toBe('Checking this post…');
  });

  test('when the row can’t be read, Check sends that post too', async () => {
    const { root, posts, open, requests } = checkingA();
    posts[0]!.refuse(new ApiError(503, 'service_unavailable'));
    await open;
    box(root).value = f.urls.a;
    enter(root);
    expect(requests).toEqual([{ url: f.urls.a }, { url: f.urls.a }]);
    expect(text(root, 'h1')).toBe('Checking this post…');
  });

  test('Back finds the box with the check’s link, as after Cancel, and Check asks again', async () => {
    const { root, requests } = checkingA();
    back(root);
    expect(title(root)).toBe('Account');
    back(root);
    expect(text(root, 'h1')).toBe('New check');
    expect(box(root).value).toBe(f.urls.a);
    expect(root.querySelector('.ct-alert')).toBeNull();
    enter(root);
    expect(requests).toEqual([{ url: f.urls.a }, { url: f.urls.a }]);
  });

  test('without a row tapped, Back finds the check still running', async () => {
    const { panel, root, checks, requests } = (() => {
      const checks: { answer(result: Result): void; signal?: AbortSignal }[] = [];
      return { ...setup((_, signal) => new Promise((answer) => checks.push({ answer, signal }))), checks };
    })();
    void panel.run(input(f.urls.a));
    panel.showAccount('sample.reader@example.com', 'google');
    panel.showVotes(f.myVotes());
    back(root);
    back(root);
    expect(text(root, 'h1')).toBe('Checking this post…');
    expect(checks[0]!.signal?.aborted).toBe(false);
    expect(requests).toHaveLength(1);
  });
});

// A check takes seconds. A sheet opened over the panel meanwhile stays, and what is typed in it: the host says when it has closed.
describe('a check’s answer while a sheet is open over the panel', () => {
  const input = (url: string): CheckInput => ({ request: { url }, draft: { handle: null, date: null, text: url, pasted: false } });
  type Check = { answer(result: Result): void; refuse(error: unknown): void };

  /** A sheet is open until `clear()`: the host keeps what is to be drawn until then. */
  function covered(host: Partial<PanelHost> = {}) {
    const checks: Check[] = [];
    const waiting: (() => void)[] = [];
    const s = setup(() => new Promise((answer, refuse) => checks.push({ answer, refuse })), { host: { whenClear: (draw) => void waiting.push(draw), ...host } });
    return { ...s, checks, waiting, clear: () => waiting.splice(0).forEach((draw) => draw()) };
  }

  test.each<[string, (check: Check) => void, string, string]>([
    ['a result', (c) => c.answer(f.b13()), '#verdict-title', 'Trust Index 51 out of 100: Uncertain'],
    ['a result this version can’t draw (20e)', (c) => c.answer({ ...f.b13(), score: { ...f.b13().score!, band: 'mostly_real' as never } }), '.ct-alert', 'This version can’t show the answer. Your text is kept. Update CrowdTrust, then try again.'],
    ['an error (20)', (c) => c.refuse(new ApiError(503, 'service_unavailable')), '.ct-alert', 'CrowdTrust is busy right now. Your text is kept. Try again in a moment.'],
    ['a link that can’t be read (04)', (c) => c.refuse(new ApiError(422, 'post_unreadable', 'deleted')), '.ct-message__title', 'Couldn’t read this post'],
  ])('%s is drawn when the sheet has closed', async (_, settles, at, drawn) => {
    const { panel, root, checks, clear, results } = covered();
    void panel.run(input(f.urls.b));
    const screen = root.firstElementChild;
    settles(checks[0]!);
    await settle();
    expect(root.firstElementChild).toBe(screen);
    expect(panel.current.kind).toBe('checking');
    expect(panel.currentResult).toBeNull();
    expect(results).toEqual([null]);
    clear();
    expect(text(root, at)).toBe(drawn);
  });

  test('a result is seen (13) when it is drawn, not before', async () => {
    const set = vi.fn(async () => {});
    const { panel, checks, clear } = covered({ lastSeen: { get: async () => null, set } });
    void panel.run(input(f.urls.b));
    checks[0]!.answer(f.b13());
    await settle();
    expect(set).not.toHaveBeenCalled();
    clear();
    expect(set).toHaveBeenCalledWith(f.ids.b, 51);
  });

  test.each<[string, (panel: Panel) => void, string]>([
    ['another check', (panel) => void panel.run(input(f.urls.a)), 'Checking this post…'],
    ['a new check', (panel) => panel.newCheck(), 'New check'],
  ])('%s meanwhile: the answer is dropped', async (_, next, title) => {
    const { panel, root, checks, clear, results } = covered();
    void panel.run(input(f.urls.b));
    checks[0]!.answer(f.b13());
    await settle();
    next(panel);
    clear();
    await settle();
    expect(text(root, 'h1')).toBe(title);
    expect(results).toEqual([null, null]);
  });

  test.each<[string, (check: Check) => void]>([
    ['answered', (c) => c.answer(f.b13())],
    ['refused, as a request called off is', (c) => c.refuse(new ApiError(0, 'aborted'))],
  ])('called off and then %s, it waits for nothing', async (_, settles) => {
    const { panel, checks, waiting } = covered();
    void panel.run(input(f.urls.b));
    panel.newCheck();
    settles(checks[0]!);
    await settle();
    expect(waiting).toHaveLength(0);
  });

  test.each<[string, (check: Check) => void]>([
    ['a result', (c) => c.answer(f.b13())],
    ['an error', (c) => c.refuse(new ApiError(503, 'service_unavailable'))],
  ])('until %s is drawn it is still that check: the same post sends nothing', async (_, settles) => {
    const { panel, checks, clear, requests } = covered();
    void panel.run(input(f.urls.b));
    settles(checks[0]!);
    await settle();
    await panel.run(input(f.urls.b));
    expect(requests).toHaveLength(1);
    clear();
    await settle();
    void panel.run(input(f.urls.b));
    expect(requests).toHaveLength(2);
  });

  test('a host that throws at it ends nothing else: the box says 20e', async () => {
    const onResult = (result: Result | null) => {
      if (result) throw new Error('host');
    };
    const { panel, root, checks, clear } = covered({ onResult });
    void panel.run(input(f.urls.b));
    checks[0]!.answer(f.b13());
    await settle();
    expect(clear).not.toThrow();
    await settle();
    clear();
    expect(text(root, '.ct-alert')).toContain('This version can’t show the answer.');
  });
});

// The service can take seconds to wake up: the reader goes on meanwhile, and the page is not drawn over that.
describe('How this score was built and Score history, when the history comes late', () => {
  const DETAILS = '.ct-links a:first-child';
  const HISTORY = '.ct-links a:last-child';
  const title = (root: Element) => text(root, '.ct-appbar__title');
  const tap = (root: Element, link: string) => root.querySelector<HTMLAnchorElement>(link)!.click();

  async function result() {
    const asked: { id: string; answer(): void; refuse(): void }[] = [];
    const api = {
      check: async (request: CheckRequest) => ({ result: request.url === f.urls.a ? f.a13() : f.b14(), fromCache: false }),
      getHistory: (id: string) =>
        new Promise((resolve, reject) =>
          asked.push({ id, answer: () => resolve(id === f.ids.b ? f.history.b14 : f.history.b13), refuse: () => reject(new ApiError(503, 'service_unavailable')) }),
        ),
      getMe: async () => f.user14(),
    } as unknown as Api;
    const s = setup(async () => f.b14(), { host: { api } });
    s.panel.checkText(f.urls.b);
    await settle();
    expect(s.panel.current.kind).toBe('result');
    return { ...s, asked };
  }

  test.each([
    ['How this score was built', DETAILS],
    ['Score history', HISTORY],
  ])('%s tapped twice is one page: Back gives the result', async (name, link) => {
    const { panel, root, asked } = await result();
    tap(root, link);
    tap(root, link);
    asked.forEach((a) => a.answer());
    await settle();
    expect(title(root)).toBe(name);
    tap(root, '.ct-appbar a');
    expect(panel.current.kind).toBe('result');
  });

  test.each<[string, (panel: Panel) => void, string]>([
    ['a new check', (panel) => panel.newCheck(), 'start'],
    ['the account page', (panel) => panel.showAccount('sample.reader@example.com', 'google'), 'account'],
    ['another post', (panel) => panel.checkText(f.urls.a), 'result'],
  ])('is not drawn over %s', async (_, next, kind) => {
    const { panel, root, asked } = await result();
    tap(root, DETAILS);
    tap(root, HISTORY);
    next(panel);
    await settle();
    asked.forEach((a) => a.answer());
    await settle();
    expect(panel.current.kind).toBe(kind);
  });

  test.each([
    ['How this score was built', DETAILS],
    ['Score history', HISTORY],
  ])('%s takes no sheet away that was opened meanwhile; asked for again, it is shown', async (name, link) => {
    const { panel, root, asked } = await result();
    tap(root, link);
    const sheet = document.createElement('dialog');
    sheet.setAttribute('open', '');
    root.querySelector('.ct-panel')!.append(sheet);
    asked[0]!.answer();
    await settle();
    expect(sheet.isConnected).toBe(true);
    expect(panel.current.kind).toBe('result');
    sheet.remove();
    tap(root, link);
    await settle();
    expect(title(root)).toBe(name);
    expect(asked).toHaveLength(1);
  });

  test('the late history of the post before is not the one of the post opened since', async () => {
    const { panel, root, asked } = await result();
    tap(root, HISTORY);
    panel.checkText(f.urls.a);
    await settle();
    asked[0]!.answer();
    await settle();
    tap(root, HISTORY);
    expect(asked.map((a) => a.id)).toEqual([f.ids.b, f.ids.a]);
    asked[1]!.answer();
    await settle();
    expect(title(root)).toBe('Score history');
    const view = panel.current;
    expect(view.kind === 'history' && view.history).toEqual(f.history.b13);
  });

  test('is not drawn over the same post checked again, nor kept for it over the list read with that result (13)', async () => {
    const asked: { answer(history: typeof f.history.b14): void }[] = [];
    const scores = [f.b13(), f.b14()];
    const api = {
      check: async () => ({ result: scores.shift()!, fromCache: false }),
      getHistory: () => new Promise((answer) => asked.push({ answer })),
    } as unknown as Api;
    const seen = new Map<string, number>();
    const lastSeen: LastSeen = { get: async (id) => seen.get(id) ?? null, set: async (id, score) => void seen.set(id, score) };
    const { panel, root } = setup(async () => f.b13(), { host: { api }, lastSeen });
    panel.checkText(f.urls.b);
    await settle();
    tap(root, HISTORY);
    panel.checkText(f.urls.b);
    await settle();
    expect(asked).toHaveLength(2);
    asked[1]!.answer(f.history.b14);
    await settle();
    expect(text(root, '.ct-verdict__change')).toContain('Changed from 51');
    asked[0]!.answer(f.history.b13);
    await settle();
    expect(panel.current.kind).toBe('result');
    tap(root, HISTORY);
    await settle();
    const view = panel.current;
    expect(view.kind === 'history' && view.history).toEqual(f.history.b14);
    expect(asked).toHaveLength(2);
  });

  test('a result drawn anew meanwhile, after a vote, is the one the page shows', async () => {
    const { panel, root, asked } = await result();
    const voted: Result = { ...f.b14(), reasons: { ...f.b14().reasons!, baseline: 51 } };
    tap(root, DETAILS);
    panel.update(voted);
    asked[0]!.answer();
    await settle();
    const view = panel.current;
    expect(view.kind === 'details' && view.result).toEqual(voted);
  });

  test('that can’t be read: How this score was built opens without it, Score history does not', async () => {
    const { panel, root, asked } = await result();
    tap(root, HISTORY);
    asked[0]!.refuse();
    await settle();
    expect(panel.current.kind).toBe('result');
    tap(root, DETAILS);
    asked[1]!.refuse();
    await settle();
    expect(title(root)).toBe('How this score was built');
  });
});
