// @vitest-environment node
import { createHash } from 'node:crypto';
import type { AddressInfo } from 'node:net';
import { readFileSync } from 'node:fs';
import { parse } from 'yaml';
import { CLIENT_VERSION_HEADER, createApi, RECOGNITION_FAILURES_HEADER } from '@shared/api/client';
import { NOTE_MAX } from '@shared/feedback';
import * as f from '../../../shared/mock/fixtures.ts';
import { SCENARIOS, server, textPostId } from '../../../shared/mock/server.ts';
import { specPath, validate } from './spec';

process.env.MOCK_DELAY_MS = '0';
let base = '';
const sent: { path: string; body: unknown }[] = [];
const recording: typeof fetch = async (input, init) => {
  sent.push({ path: new URL(String(input)).pathname, body: init?.body ? JSON.parse(String(init.body)) : undefined });
  return fetch(input, init);
};

beforeAll(async () => {
  await new Promise<void>((r) => server.listen(0, r));
  base = `http://localhost:${(server.address() as AddressInfo).port}`;
});
afterAll(() => new Promise<void>((r) => server.close(() => r())));

const anon = (pollMs = 1000) => createApi({ baseUrl: base, token: async () => null, fetch: recording, pollMs });
const signedIn = () => createApi({ baseUrl: base, token: async () => 'mock-token-sample', fetch: recording });
/** Its retries don't wait. */
const hasty = () => createApi({ baseUrl: base, token: async () => 'mock-token-sample', fetch: recording, pause: async () => {} });
const requests = async () => (await (await fetch(`${base}/__mock/requests`)).json()) as Record<string, number>;
const reset = () => fetch(`${base}/__mock/requests`, { method: 'DELETE' });
const play = async (name: string) => (await (await fetch(`${base}/__mock/scenario?name=${name}`)).json()) as { scenario: string };

test('hashes pasted text like the PostId schema', () => {
  const zeroWidthSpace = String.fromCharCode(0x200b);
  expect(textPostId(` ${f.texts.buses}${zeroWidthSpace} `)).toBe(f.ids.pasted);
});

test('every response matches the spec', async () => {
  const { result } = await anon().check({ url: f.urls.b });
  expect(validate('Result', result)).toEqual([]);
  expect(validate('Result', (await anon().check({ text: f.texts.buses })).result)).toEqual([]);
  expect(validate('History', await anon().getHistory(f.ids.b))).toEqual([]);
  expect(validate('VoteResult', await signedIn().vote(f.ids.b, 'real'))).toEqual([]);
  expect(validate('Result', await signedIn().getPost(f.ids.b))).toEqual([]);
  expect(validate('User', await signedIn().getMe())).toEqual([]);
  expect(validate('VoteList', await signedIn().listMyVotes())).toEqual([]);
  expect(validate('NeedsVotesList', await signedIn().listNeedsVotes())).toEqual([]);
  await signedIn().recordConsent('1');
  await anon().helpful(f.ids.b, true);
  await anon().report(f.ids.b, { option: 'broken_link', note: 'The fact-check link gives a 404.' });
});

test('a deleted post’s link is a 422 with reason deleted (04)', async () => {
  await expect(anon().check({ url: f.urls.unreadable })).rejects.toMatchObject({ status: 422, code: 'post_unreadable', reason: 'deleted' });
});

test('a link X didn’t answer for is a 422 with reason unavailable (04b, API v1.3)', async () => {
  await expect(anon().check({ url: f.urls.unavailable })).rejects.toMatchObject({ status: 422, code: 'post_unreadable', reason: 'unavailable' });
});

test('the page text of a link X didn’t answer for is checked under the text’s id, never the link’s (system design 4.1.3)', async () => {
  const pageText = 'The harbour ferry will run every 15 minutes from Monday, the operator says.';
  const { result } = await anon().check({ url: f.urls.unavailable, page_text: pageText });
  expect(validate('Result', result)).toEqual([]);
  expect(result.post).toMatchObject({ post_id: textPostId(pageText), source: 'text', read_via: 'page_text', url: null, author_handle: null, text: pageText });
  // The link's own id has no result; the text's has, and pasting the same text finds it.
  await expect(anon().getPost('x:1845567890123456789')).rejects.toMatchObject({ status: 404 });
  expect((await anon().getPost(textPostId(pageText))).post.read_via).toBe('page_text');
  const pasted = await anon().check({ text: pageText });
  expect(pasted.fromCache).toBe(true);
  expect(pasted.result.post.post_id).toBe(textPostId(pageText));
});

test('a private post’s link is a 422 with reason private, its page text discarded (04c)', async () => {
  await expect(anon().check({ url: f.urls.private, page_text: 'Only for my followers.' })).rejects.toMatchObject({ status: 422, code: 'post_unreadable', reason: 'private' });
});

test('a short link or a link to another site is a 422 with reason unsupported_link (04d)', async () => {
  await expect(anon().check({ url: f.urls.shortLink })).rejects.toMatchObject({ status: 422, code: 'post_unreadable', reason: 'unsupported_link' });
  await expect(anon().check({ url: 'https://www.facebook.com/some/post' })).rejects.toMatchObject({ reason: 'unsupported_link' });
});

test('every request body matches the spec', () => {
  for (const { path, body } of sent.filter((s) => s.body)) {
    const schema = path === '/checks' ? 'CheckRequest' : path === '/me/consent' ? 'ConsentRequest' : path.endsWith('/feedback') ? 'FeedbackRequest' : path.endsWith('/reports') ? 'ReportRequest' : 'VoteRequest';
    expect(validate(schema, body)).toEqual([]);
  }
});

test('a feedback or report body with a field the spec does not have is a 400', async () => {
  const post = (path: string, body: unknown) => fetch(`${base}/posts/${encodeURIComponent(f.ids.b)}/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  expect((await post('feedback', { helpful: true })).status).toBe(204);
  expect((await post('feedback', { helpful: true, participant: 'P07' })).status).toBe(400);
  expect((await post('reports', { option: 'other', note: 'A note.' })).status).toBe(204);
  expect((await post('reports', { option: 'other', problem: 'other' })).status).toBe(400);
});

test('the report sheet’s limit on the note is the spec’s', () => {
  expect(validate('ReportRequest', { option: 'other', note: 'x'.repeat(NOTE_MAX) })).toEqual([]);
  expect(validate('ReportRequest', { option: 'other', note: 'x'.repeat(NOTE_MAX + 1) })).not.toEqual([]);
});

test('feedback on a post with no result is a 404', async () => {
  await expect(anon().helpful('x:1845000000000000099', true)).rejects.toMatchObject({ status: 404, code: 'not_found' });
});

test('a post with no result is a 404 (22b)', async () => {
  await expect(anon().getPost('x:1845000000000000099')).rejects.toMatchObject({ status: 404, code: 'not_found' });
});

test('a pasted text the mock has checked can be read again, with its history (22, 22f)', async () => {
  const text = `${f.texts.buses} The council said so on Tuesday.`;
  const { result } = await anon().check({ text });
  const again = await anon().getPost(textPostId(text));
  expect(again).toEqual(result);
  expect(validate('Result', again)).toEqual([]);
  const history = await anon().getHistory(textPostId(text));
  expect(validate('History', history)).toEqual([]);
  expect(history.entries.map((e) => [e.cause, e.after])).toEqual([['first_check', 54]]);
});

describe('scenarios', () => {
  afterEach(() => play('normal'));

  test('a name the mock doesn’t know plays normal', async () => {
    expect(await play('reasons_pending')).toEqual({ scenario: 'normal' });
  });

  test.each([
    ['busy', { status: 503, code: 'service_unavailable', retryAfter: 30 }],
    ['rate_limited', { status: 429, code: 'rate_limited', retryAfter: 60 }],
    ['check_failed', { status: 422, code: 'check_failed' }],
    ['no_connection', { status: 0, code: 'network' }],
    ['unknown_answer', { status: 200, code: 'unknown' }],
  ])('%s fails the check the way its state needs (20 to 20e)', async (name, error) => {
    await play(name);
    await expect(hasty().check({ text: f.texts.buses })).rejects.toMatchObject(error);
  });

  test.each([
    ['busy', 503, 'service_unavailable', '30'],
    ['busy_once', 503, 'service_unavailable', '1'],
    ['rate_limited', 429, 'rate_limited', '60'],
  ])('%s answers %i with the contract’s Error and its retry_after in Retry-After, which a page may read', async (name, status, code, seconds) => {
    await play(name);
    const res = await fetch(`${base}/checks`, { method: 'POST', body: JSON.stringify({ text: f.texts.buses }) });
    expect([res.status, res.headers.get('Retry-After')]).toEqual([status, seconds]);
    expect(res.headers.get('Access-Control-Expose-Headers')).toContain('Retry-After');
    const body = (await res.json()) as { code: string; retry_after: number };
    expect(validate('Error', body)).toEqual([]);
    expect(body).toMatchObject({ code, retry_after: Number(seconds) });
  });

  test('busy_once refuses the first request only', async () => {
    await play('busy_once');
    await reset();
    expect((await hasty().check({ url: f.urls.b })).result.score?.trust_index).toBe(51);
    expect(await requests()).toEqual({ 'POST /checks': 2 });
    // Picked again, it refuses again; whatever comes first.
    await play('busy_once');
    expect(await hasty().getPost(f.ids.b)).toMatchObject({ post: { post_id: f.ids.b } });
    expect(await requests()).toEqual({ 'POST /checks': 2, [`GET /posts/${f.ids.b}`]: 2 });
  });

  // The one answer outside the contract: the hosting platform's, which has no Error object (system design B.4). The
  // contract describes the service's answers only, so these two scenarios are not validated against it.
  test('platform_busy and platform_full answer 429 with no body and no CORS headers', async () => {
    for (const name of ['platform_busy', 'platform_full']) {
      await play(name);
      const res = await fetch(`${base}/checks`, { method: 'POST', body: JSON.stringify({ text: f.texts.buses }) });
      expect([res.status, await res.text(), res.headers.get('Access-Control-Allow-Origin'), res.headers.get('Retry-After')]).toEqual([429, '', null, null]);
    }
  });

  test('platform_busy refuses the first two requests, platform_full every one', async () => {
    await play('platform_busy');
    await reset();
    expect((await hasty().check({ url: f.urls.b })).result.score?.trust_index).toBe(51);
    expect(await requests()).toEqual({ 'POST /checks': 3 });
    await play('platform_full');
    await reset();
    await expect(hasty().check({ url: f.urls.b })).rejects.toMatchObject({ status: 429, code: 'service_unavailable' });
    await expect(hasty().helpful(f.ids.b, true)).rejects.toMatchObject({ status: 429, code: 'service_unavailable' });
    expect(await requests()).toEqual({ 'POST /checks': 4, [`POST /posts/${f.ids.b}/feedback`]: 1 });
  });

  test('vote_slow answers a vote after 2 s', async () => {
    await play('vote_slow');
    await reset();
    const sent = performance.now();
    expect(validate('VoteResult', await signedIn().vote(f.ids.b, 'real'))).toEqual([]);
    // A timer may fire a fraction of a millisecond early.
    expect(performance.now() - sent).toBeGreaterThan(1990);
    expect(await requests()).toEqual({ [`POST /posts/${f.ids.b}/vote`]: 1 });
  });

  test('the count of requests is by method and path, and leaves out preflights and the mock’s own routes', async () => {
    await reset();
    await fetch(`${base}/checks`, { method: 'OPTIONS' });
    await play('normal');
    await anon().getPost(f.ids.b);
    await anon().getPost(f.ids.b);
    await anon().getHistory(f.ids.b);
    expect(await requests()).toEqual({ [`GET /posts/${f.ids.b}`]: 2, [`GET /posts/${f.ids.b}/history`]: 1 });
    await reset();
    expect(await requests()).toEqual({});
  });

  test('shared/README.md has a row for every scenario', () => {
    const rows = readFileSync(new URL('../../../shared/README.md', import.meta.url), 'utf8').split('\n').filter((line) => line.startsWith('| `'));
    const named = rows.flatMap((row) => Array.from((row.split('|')[1] ?? '').matchAll(/`(\w+)`/g), (m) => m[1]));
    expect(named).toEqual(expect.arrayContaining([...SCENARIOS]));
  });

  test('a link that can’t be read stays unreadable when the check would fail (04)', async () => {
    await play('check_failed');
    await expect(anon().check({ url: f.urls.unreadable })).rejects.toMatchObject({ code: 'post_unreadable', reason: 'deleted' });
  });

  test('slow keeps a check running (06b) until another scenario is picked', async () => {
    await play('slow');
    const stages: string[] = [];
    const pending = anon(5).check({ url: f.urls.b }, { onProgress: (p) => stages.push(p.stage) });
    // Still running after three polls, however long a busy machine takes over them: no fixed wait.
    await vi.waitFor(() => expect(stages.length).toBeGreaterThan(2), { timeout: 10_000, interval: 5 });
    await play('normal');
    const { result } = await pending;
    expect(result.score?.trust_index).toBe(51);
  });

  test('no_consent: the account has not agreed, so a vote is 403 consent_required until the agreement arrives (14b)', async () => {
    await play('no_consent');
    const me = await signedIn().getMe();
    expect(validate('User', me)).toEqual([]);
    expect(me.privacy_notice_version).toBeNull();
    // An account that never agreed has never voted.
    expect(me.record).toEqual({ new_account: true, matched: 0, missed: 0 });
    expect(await signedIn().listMyVotes()).toEqual({ votes: [] });
    await expect(signedIn().vote(f.ids.b, 'real')).rejects.toMatchObject({ status: 403, code: 'consent_required' });
    await signedIn().recordConsent('1');
    expect((await signedIn().getMe()).privacy_notice_version).toBe('1');
    expect(validate('VoteResult', await signedIn().vote(f.ids.b, 'real'))).toEqual([]);
    await play('no_consent');
    expect((await signedIn().getMe()).privacy_notice_version).toBeNull();
  });

  test('the agreement needs a token and the current version of the notice', async () => {
    await expect(anon().recordConsent('1')).rejects.toMatchObject({ status: 401, code: 'unauthorized' });
    await expect(signedIn().recordConsent('2')).rejects.toMatchObject({ status: 400, code: 'invalid_request' });
    const raw = await fetch(`${base}/me/consent`, { method: 'POST', headers: { Authorization: 'Bearer mock-token-sample', 'Content-Type': 'application/json' }, body: JSON.stringify({ version: '1', at: 'now' }) });
    expect(raw.status).toBe(400);
    expect(validate('Error', await raw.json())).toEqual([]);
  });

  test('after_correction: Sample B is paused for every reader until the next day, and a vote is 409 (API v1.7)', async () => {
    await play('after_correction');
    const paused = { can_vote: false, cannot_vote_reason: 'voting_paused', voting_reopens_on: '2026-10-15' };
    const { result } = await anon().check({ url: f.urls.b });
    expect(result).toEqual(f.b14Corrected());
    expect(validate('Result', result)).toEqual([]);
    expect(result.crowd).toMatchObject(paused);
    const mine = await signedIn().getPost(f.ids.b);
    expect(validate('Result', mine)).toEqual([]);
    expect(mine.crowd).toMatchObject(paused);
    const history = await anon().getHistory(f.ids.b);
    expect(validate('History', history)).toEqual([]);
    expect(history.entries[0]).toMatchObject({ cause: 'correction', before: 10, after: 51, chain_status: 'pending' });
    await expect(signedIn().vote(f.ids.b, 'real')).rejects.toMatchObject({ status: 409, code: 'voting_closed' });
  });

  test('a vote on a post whose verdict is published is 409 voting_closed', async () => {
    expect((await anon().getPost(f.ids.a)).crowd).toMatchObject({ can_vote: false, cannot_vote_reason: 'verdict_published', voting_reopens_on: null });
    await expect(signedIn().vote(f.ids.a, 'fake')).rejects.toMatchObject({ status: 409, code: 'voting_closed' });
  });

  test('author_removed plays 09e and 09f on Sample B', async () => {
    await play('author_removed');
    const { result } = await anon().check({ url: f.urls.b });
    expect(result).toEqual(f.b12Removed());
    expect(await anon().getHistory(f.ids.b)).toEqual(f.history.b12Removed);
    expect(validate('Result', result)).toEqual([]);
  });

  // The private record (system design 4.1.6.8): the account and its votes on three days of the reader's story.
  test.each([
    ['normal', f.user14(), f.myVotes()],
    ['after_fact_check', f.user14(), f.myVotes()],
    ['new_account', f.user(), { votes: [] }],
    ['votes_settled', f.user20Nov(), f.myVotes20Nov()],
  ])('%s: the account and its votes are the same day’s (19 to 19f, 26 to 26d)', async (name, me, list) => {
    await play(name);
    expect(await signedIn().getMe()).toEqual(me);
    expect(await signedIn().listMyVotes()).toEqual(list);
    for (const path of ['/me', '/me/votes']) expect((await fetch(`${base}${path}`)).status).toBe(401);
  });

  test('votes_settled: the rows of Samples B and D open what they say, 13’s result and 12c’s', async () => {
    await play('votes_settled');
    const row = async (id: string) => (await signedIn().listMyVotes()).votes.find((v) => v.post_id === id);
    for (const [id, result] of [[f.ids.b, f.b14()], [f.ids.d, f.d13Nov()]] as const) {
      expect(await anon().getPost(id)).toEqual(result);
      expect(await row(id)).toMatchObject({ text: result.post.text, trust_index: result.score!.trust_index, band: result.score!.band });
    }
    expect(await anon().getHistory(f.ids.b)).toEqual(f.history.b14);
  });

  test.each([
    ['high_weight', f.d14()],
    ['rechecks_ended', f.d13Nov()],
  ])('%s plays its state on Sample D (10c, 12c)', async (name, expected) => {
    await play(name);
    expect((await anon().check({ url: f.urls.d })).result).toEqual(expected);
    expect(await anon().getPost(f.ids.d)).toEqual(expected);
  });
});

describe('Which words mattered (system design B.6)', () => {
  /** The answer of GET /posts/{post_id}/explanation, against the contract's Explanation (v1.5), with no other field. */
  const FIELDS = ['model_version', 'status', 'text_sha256', 'words'];
  const errorsOf = (value: unknown) => {
    const extra = Object.keys(value as object).filter((key) => !FIELDS.includes(key));
    return [...validate('Explanation', value), ...extra.map((key) => `/${key} is not in the contract`)];
  };
  const sha256 = (text: string) => createHash('sha256').update(text, 'utf8').digest('hex');
  const raw = async (postId: string) => fetch(`${base}/posts/${encodeURIComponent(postId)}/explanation`);

  afterEach(() => play('normal'));

  test.each([
    ['B', f.ids.b, f.b13(), f.words.b],
    ['the pasted text', f.ids.pasted, f.pasted13(), f.words.b],
    ['A', f.ids.a, f.a13(), f.words.a],
    ['D', f.ids.d, f.d13(), f.words.d],
  ])('Sample %s’s words have the shape B.6 gives, with the model version and text hash its score was made with', async (_, postId, result, words) => {
    const answer = await anon().explanation(postId);
    expect(errorsOf(answer)).toEqual([]);
    expect(answer).toEqual({ status: 'ready', words, model_version: result.score!.model_version, text_sha256: sha256(result.post.text) });
  });

  test('Sample C has words once it is checked anyway (05b), and none before (a 404, as for a post with no result)', async () => {
    await expect(anon().explanation(f.ids.c)).rejects.toMatchObject({ status: 404, code: 'not_found' });
    await anon().check({ url: f.urls.c, override_gate: true });
    expect(await anon().explanation(f.ids.c)).toMatchObject({ status: 'ready', words: f.words.c, text_sha256: sha256(f.c13().post.text) });
  });

  test('a pasted text’s hash is the one in its post ID', async () => {
    expect((await anon().explanation(f.ids.pasted)).text_sha256).toBe(f.ids.pasted.slice('text:'.length));
  });

  test('a text outside the samples has no word details (16g)', async () => {
    const text = `${f.texts.buses} Twice.`;
    await anon().check({ text });
    const answer = await anon().explanation(textPostId(text));
    expect(errorsOf(answer)).toEqual([]);
    expect(answer).toMatchObject({ status: 'unavailable', words: [], text_sha256: sha256(text) });
  });

  test('a post with no result is a 404 (16g)', async () => {
    await expect(anon().explanation('x:1845000000000000099')).rejects.toMatchObject({ status: 404, code: 'not_found' });
  });

  test('words_unavailable answers every post with no word details (16g, 22k), and checks are as in normal', async () => {
    await play('words_unavailable');
    const answer = await anon().explanation(f.ids.pasted);
    expect(errorsOf(answer)).toEqual([]);
    expect(answer).toMatchObject({ status: 'unavailable', words: [] });
    expect((await anon().check({ url: f.urls.b })).result).toEqual(f.b13());
  });

  test.each([
    ['words_busy', { status: 503, code: 'service_unavailable', retryAfter: 2 }],
    ['words_rate_limited', { status: 429, code: 'rate_limited', retryAfter: 60 }],
  ])('%s fails the ask the way its line needs, with retry_after (16h, 22l)', async (name, error) => {
    await play(name);
    await expect(anon().explanation(f.ids.pasted)).rejects.toMatchObject(error);
    const res = await raw(f.ids.pasted);
    expect(validate('Error', await res.json())).toEqual([]);
    expect((await anon().check({ text: f.texts.buses })).result.score?.trust_index).toBe(54);
  });
});

describe('the clients’ headers (system design 4.1.3, table 4.10)', () => {
  const parameters = (parse(readFileSync(specPath, 'utf8')) as { components: { parameters: Record<string, { name: string; in: string }> } }).components.parameters;

  test('the names the client sends are the contract’s ClientVersion and ClientRecognitionFailures', () => {
    expect(parameters.ClientVersion).toMatchObject({ name: CLIENT_VERSION_HEADER, in: 'header' });
    expect(parameters.ClientRecognitionFailures).toMatchObject({ name: RECOGNITION_FAILURES_HEADER, in: 'header' });
  });

  test('the mock allows both in its CORS answer, as the service does, so a browser’s preflight lets them through', async () => {
    const res = await fetch(`${base}/checks`, { method: 'OPTIONS', headers: { Origin: 'http://localhost:5173', 'Access-Control-Request-Method': 'POST' } });
    const allowed = (res.headers.get('Access-Control-Allow-Headers') ?? '').split(',').map((h) => h.trim().toLowerCase());
    expect(allowed).toEqual(expect.arrayContaining([CLIENT_VERSION_HEADER.toLowerCase(), RECOGNITION_FAILURES_HEADER.toLowerCase()]));
  });
});
