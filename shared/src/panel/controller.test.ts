import * as f from '../../mock/fixtures.ts';
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { CheckRequest, Result } from '../api/types';
import { Panel, type LastSeen } from './controller';

function setup(check: (req: CheckRequest, signal?: AbortSignal) => Promise<Result>, lastSeen?: LastSeen) {
  const requests: CheckRequest[] = [];
  const api = {
    check: async (req: CheckRequest, o?: { signal?: AbortSignal }) => {
      requests.push(req);
      return { result: await check(req, o?.signal), fromCache: false };
    },
    getHistory: async () => f.history.b14,
  } as unknown as Api;
  const results: (Result | null)[] = [];
  const root = document.createElement('div');
  document.body.replaceChildren(root);
  const panel = new Panel(root, { api, links: { howItWorks: '/how', weighting: '/how#evidence', privacy: '/how#data' }, lastSeen, onResult: (r) => results.push(r) });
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

test('text over 5,000 characters is not sent', () => {
  const { panel, root, requests } = setup(async () => f.pasted13());
  panel.checkText('a '.repeat(2600));
  expect(requests).toEqual([]);
  expect(root.textContent).toContain('This text is too long.');
});

test('a score that changed since last view says so (13)', async () => {
  const seen = new Map<string, number>([[f.ids.b, 51]]);
  const store: LastSeen = { get: async (id) => seen.get(id) ?? null, set: async (id, s) => void seen.set(id, s) };
  const { panel, root } = setup(async () => f.b14(), store);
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
