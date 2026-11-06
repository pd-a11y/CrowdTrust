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
  const panel = new Panel(root, { api, links: { howItWorks: '/how', weighting: '/how#evidence', privacy: '/how#data' }, lastSeen, onResult: (r) => results.push(r), ...host });
  return { panel, root, requests, results };
}

const text = (root: Element, sel: string) => root.querySelector(sel)?.textContent;
const settle = () => new Promise((r) => setTimeout(r, 0));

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

test.each([
  [new ApiError(422, 'post_unreadable', 'private'), 'Couldn’t read this post'],
  [new ApiError(503, 'service_unavailable'), 'CrowdTrust is busy right now.'],
  [new ApiError(429, 'rate_limited'), 'Too many checks in a short time.'],
  [new ApiError(0, 'network'), 'CrowdTrust is busy right now.'],
])('%s keeps the input', async (error, message) => {
  const { panel, root } = setup(() => Promise.reject(error));
  panel.checkText(f.texts.buses);
  await settle();
  expect(root.textContent).toContain(message);
  expect(root.querySelector('textarea')?.value).toBe(f.texts.buses);
});

test('when X didn’t respond, the link stays in the box so Check tries again (04b)', async () => {
  const { panel, root } = setup(() => Promise.reject(new ApiError(422, 'post_unreadable', 'unavailable')));
  panel.checkText(f.urls.unavailable);
  await settle();
  expect(text(root, '.ct-message__body')).toBe('X didn’t respond. Check again in a moment.');
  expect(root.querySelector('textarea')?.value).toBe(f.urls.unavailable);
});

test('Cancel returns to the paste box with the text kept', async () => {
  const { panel, root } = setup((_, signal) => new Promise((_, reject) => signal?.addEventListener('abort', () => reject(new ApiError(0, 'aborted')))));
  panel.checkText(f.texts.buses);
  root.querySelector<HTMLButtonElement>('#checking-cancel')!.click();
  await settle();
  expect(root.querySelector('textarea')?.value).toBe(f.texts.buses);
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

test('an empty box says what to paste, and nothing is sent (01b)', () => {
  const { panel, root, requests } = setup(async () => f.b13());
  panel.checkText('   ');
  expect(requests).toEqual([]);
  expect(text(root, '#paste-error')).toBe('Nothing to check yet. Paste a link to a post, or the text itself.');
  expect(root.querySelector('textarea')?.getAttribute('aria-invalid')).toBe('true');
  expect(text(root, '.ct-paste .ct-button')).toBe('Check');
});

test('text over 5,000 characters is not sent, and stays in the box (01c)', () => {
  const { panel, root, requests } = setup(async () => f.pasted13());
  panel.checkText(f.texts.article);
  expect(requests).toEqual([]);
  expect(text(root, '#paste-error')).toBe('Over 5,000 characters. Paste just the part that makes the claim.');
  expect(root.querySelector('textarea')?.value).toBe(f.texts.article);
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

test('reasons that arrive later fill in, asked for every 2 seconds (09b)', async () => {
  vi.useFakeTimers();
  try {
    let reads = 0;
    const { panel, root } = setup(async () => f.b12Pending(), { getPost: async () => (++reads < 2 ? f.b12Pending() : f.b12()) });
    panel.checkText(f.urls.b);
    await vi.advanceTimersByTimeAsync(0);
    expect(text(root, '.ct-reasons__later')).toBe('Still being worked out. Usually a few seconds.');
    expect(root.querySelector('.ct-reasons__later')?.getAttribute('role')).toBe('status');
    expect(root.querySelector('.ct-helpful')).toBeNull();
    await vi.advanceTimersByTimeAsync(2000);
    expect(reads).toBe(1);
    expect(root.querySelector('.ct-reasons__later')).not.toBeNull();
    await vi.advanceTimersByTimeAsync(2000);
    expect(reads).toBe(2);
    expect(root.querySelectorAll('.ct-reason')).toHaveLength(3);
    expect(root.querySelector('.ct-helpful')).not.toBeNull();
  } finally {
    vi.useRealTimers();
  }
});

test('after 30 tries without reasons, the panel says they are unavailable (09c)', async () => {
  vi.useFakeTimers();
  try {
    let reads = 0;
    const { panel, root } = setup(async () => f.b12Pending(), { getPost: async () => (reads++, f.b12Pending()) });
    panel.checkText(f.urls.b);
    await vi.advanceTimersByTimeAsync(60000);
    expect(reads).toBe(30);
    expect(text(root, '.ct-reasons__later')).toBe('Not available for this check. The score isn’t affected.');
    await vi.advanceTimersByTimeAsync(10000);
    expect(reads).toBe(30);
  } finally {
    vi.useRealTimers();
  }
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
