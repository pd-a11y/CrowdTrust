import * as f from '../../mock/fixtures.ts';
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { CheckRequest, Result } from '../api/types';
import { localFeedback } from '../feedback';
import { Panel, type LastSeen, type PanelHost } from './controller';

interface Options {
  lastSeen?: LastSeen;
  getPost?: () => Promise<Result>;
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

test('daily rechecks ended: only the status line changes, and voting stays open (12c)', async () => {
  const { panel, root } = setup(async () => f.d13Nov());
  panel.checkText(f.urls.d);
  await settle();
  expect(text(root, '.ct-act .ct-status')).toBe('No fact-check found. Daily rechecks ended on 12 Nov 2026.');
  expect(root.querySelector('.ct-vote')).not.toBeNull();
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

test('the account page opens the privacy policy in a new tab (19)', () => {
  const { panel, root } = setup(async () => f.b13());
  panel.showAccount('sample.reader@example.com', 'password');
  const privacy = Array.from(root.querySelectorAll<HTMLAnchorElement>('.ct-account__links a')).find((a) => a.textContent?.startsWith('Privacy'))!;
  expect([privacy.getAttribute('href'), privacy.target, privacy.rel, privacy.textContent]).toEqual(['/privacy', '_blank', 'noopener', 'Privacy, opens in a new tab']);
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
