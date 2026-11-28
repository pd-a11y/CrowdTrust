import { createApi } from './client';
import type { Check } from './types';

type Call = { url: string; method: string; auth: string | null; body: unknown };

function fakeFetch(responses: (Response | Error)[]) {
  const calls: Call[] = [];
  const f: typeof fetch = async (input, init) => {
    const headers = (init?.headers ?? {}) as Record<string, string>;
    calls.push({ url: String(input), method: init?.method ?? 'GET', auth: headers.Authorization ?? null, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const next = responses.shift();
    if (!next) throw new Error('no response');
    if (next instanceof Error) throw next;
    return next;
  };
  return { f, calls };
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const running: Check = { check_id: 'chk_01', post_id: 'x:1', status: 'running', progress: { stage: 'scoring', typical_seconds: 4.8 } };
const result = { post: { post_id: 'x:1' } };
const doneCheck = { check_id: 'chk_01', post_id: 'x:1', status: 'done', from_cache: true, result };

test('returns a finished check', async () => {
  const { f, calls } = fakeFetch([json(200, doneCheck)]);
  const api = createApi({ baseUrl: 'https://api.test/v1', token: async () => null, fetch: f });
  await expect(api.check({ url: 'https://x.com/a/status/1' })).resolves.toEqual({ result, fromCache: true });
  expect(calls[0]).toMatchObject({ url: 'https://api.test/v1/checks', method: 'POST', auth: null, body: { url: 'https://x.com/a/status/1' } });
});

test('polls a running check and reports progress (202)', async () => {
  const { f, calls } = fakeFetch([json(202, running), json(200, running), json(200, doneCheck)]);
  const progress: unknown[] = [];
  const api = createApi({ baseUrl: 'https://api.test', token: async () => 'tok', fetch: f, pollMs: 1 });
  await api.check({ text: 'x' }, { onProgress: (p) => progress.push(p) });
  expect(calls.map((c) => c.url)).toEqual(['https://api.test/checks', 'https://api.test/checks/chk_01', 'https://api.test/checks/chk_01']);
  expect(calls[1]?.auth).toBe('Bearer tok');
  expect(progress).toHaveLength(2);
});

test('a failed check throws its error', async () => {
  const { f } = fakeFetch([json(200, { check_id: 'c', post_id: 'x:1', status: 'failed', error: { code: 'service_unavailable', message: 'm', retry_after: 30 } })]);
  const api = createApi({ baseUrl: 'https://api.test', token: async () => null, fetch: f });
  await expect(api.check({ text: 'x' })).rejects.toMatchObject({ code: 'service_unavailable', retryAfter: 30 });
});

test.each([
  ['a status this version doesn’t know', { check_id: 'c', post_id: 'x:1', status: 'queued' }],
  ['a finished check without its result', { check_id: 'c', post_id: 'x:1', status: 'done' }],
])('%s is an answer it can’t show (20e)', async (_, body) => {
  const { f } = fakeFetch([json(200, body)]);
  const api = createApi({ baseUrl: 'https://api.test', token: async () => null, fetch: f });
  await expect(api.check({ text: 'x' })).rejects.toMatchObject({ code: 'unknown' });
});

test('a running check that turns into a status this version doesn’t know stops polling (20e)', async () => {
  const { f, calls } = fakeFetch([json(202, running), json(200, { ...running, status: 'paused' })]);
  const api = createApi({ baseUrl: 'https://api.test', token: async () => null, fetch: f, pollMs: 1 });
  await expect(api.check({ text: 'x' })).rejects.toMatchObject({ code: 'unknown' });
  expect(calls).toHaveLength(2);
});

test.each([
  [422, { code: 'post_unreadable', message: 'm', reason: 'deleted' }, { code: 'post_unreadable', reason: 'deleted' }],
  [422, { code: 'check_failed', message: 'm' }, { code: 'check_failed' }],
  [429, { code: 'rate_limited', message: 'm', retry_after: 60 }, { code: 'rate_limited', retryAfter: 60 }],
  [503, { code: 'service_unavailable', message: 'm' }, { code: 'service_unavailable' }],
])('maps HTTP %i to its error code', async (status, body, expected) => {
  const { f } = fakeFetch([json(status, body)]);
  const api = createApi({ baseUrl: 'https://api.test', token: async () => null, fetch: f });
  await expect(api.check({ text: 'x' })).rejects.toMatchObject({ status, ...expected });
});

test.each([429, 503])('a %i without an Error object comes from the platform, so it is busy (B.4)', async (status) => {
  const { f } = fakeFetch([new Response('Rate exceeded.', { status })]);
  const api = createApi({ baseUrl: 'https://api.test', token: async () => null, fetch: f });
  await expect(api.check({ text: 'x' })).rejects.toMatchObject({ status, code: 'service_unavailable' });
});

test('a network failure is `network`', async () => {
  const { f } = fakeFetch([new TypeError('Failed to fetch')]);
  const api = createApi({ baseUrl: 'https://api.test', token: async () => null, fetch: f });
  await expect(api.getPost('x:1')).rejects.toMatchObject({ status: 0, code: 'network' });
});

test('Cancel aborts the poll', async () => {
  const { f } = fakeFetch([json(202, running)]);
  const api = createApi({ baseUrl: 'https://api.test', token: async () => null, fetch: f, pollMs: 10_000 });
  const ctl = new AbortController();
  const pending = api.check({ text: 'x' }, { signal: ctl.signal });
  setTimeout(() => ctl.abort(), 5);
  await expect(pending).rejects.toMatchObject({ code: 'aborted' });
});

test('the word details need no sign-in, and their errors keep retry_after (B.6, ahead of the contract)', async () => {
  const answer = { status: 'ready', words: [{ word: 'council', direction: 'real', weight: 1 }], model_version: '4i4o-2026-10', text_sha256: 'a'.repeat(64) };
  const { f, calls } = fakeFetch([
    json(200, answer),
    json(503, { code: 'service_unavailable', message: 'm', retry_after: 2 }),
    json(429, { code: 'rate_limited', message: 'm', retry_after: 60 }),
    json(404, { code: 'not_found', message: 'm' }),
  ]);
  const api = createApi({ baseUrl: 'https://api.test', token: async () => 'tok', fetch: f });
  await expect(api.explanation('x:1')).resolves.toEqual(answer);
  await expect(api.explanation('x:1')).rejects.toMatchObject({ status: 503, code: 'service_unavailable', retryAfter: 2 });
  await expect(api.explanation('x:1')).rejects.toMatchObject({ status: 429, code: 'rate_limited', retryAfter: 60 });
  await expect(api.explanation('x:1')).rejects.toMatchObject({ status: 404, code: 'not_found' });
  expect(calls.map((c) => [c.method, c.url, c.auth])).toEqual(Array.from({ length: 4 }, () => ['GET', 'https://api.test/posts/x%3A1/explanation', null]));
});

test('a later ask calls the word details off', async () => {
  const ctl = new AbortController();
  ctl.abort();
  const api = createApi({ baseUrl: 'https://api.test', token: async () => null, fetch: fakeFetch([new TypeError('The operation was aborted.')]).f });
  await expect(api.explanation('x:1', { signal: ctl.signal })).rejects.toMatchObject({ status: 0, code: 'aborted' });
});

test('votes and account calls need a token; history never sends one (FR-VT-1, FR-HS-2)', async () => {
  const signedOut = createApi({ baseUrl: 'https://api.test', token: async () => null, fetch: fakeFetch([]).f });
  await expect(signedOut.vote('x:1', 'real')).rejects.toMatchObject({ status: 401, code: 'unauthorized' });
  await expect(signedOut.deleteMe()).rejects.toMatchObject({ code: 'unauthorized' });

  const { f, calls } = fakeFetch([json(200, { post_id: 'x:1', entries: [] }), json(200, {}), new Response(null, { status: 204 })]);
  const api = createApi({ baseUrl: 'https://api.test', token: async () => 'tok', fetch: f });
  await api.getHistory('x:1');
  await api.vote('x:1', 'fake');
  await api.deleteMe();
  expect(calls.map((c) => [c.method, c.url, c.auth])).toEqual([
    ['GET', 'https://api.test/posts/x%3A1/history', null],
    ['POST', 'https://api.test/posts/x%3A1/vote', 'Bearer tok'],
    ['DELETE', 'https://api.test/me', 'Bearer tok'],
  ]);
});
