// @vitest-environment node
import type { AddressInfo } from 'node:net';
import { createApi } from '@shared/api/client';
import * as f from '../../../shared/mock/fixtures.ts';
import { server, textPostId } from '../../../shared/mock/server.ts';
import { validate } from './spec';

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

const anon = () => createApi({ baseUrl: base, token: async () => null, fetch: recording });
const signedIn = () => createApi({ baseUrl: base, token: async () => 'mock-token-sample', fetch: recording });

test('hashes pasted text like the PostId schema', () => {
  expect(textPostId(` ${f.texts.buses}\u200b `)).toBe(f.ids.pasted);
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
  await anon().helpful(f.ids.b, true);
  await anon().report(f.ids.b, { problem: 'link', details: 'The fact-check link gives a 404.' });
});

test('every request body matches the spec', () => {
  for (const { path, body } of sent.filter((s) => s.body)) {
    const schema = path === '/checks' ? 'CheckRequest' : path.endsWith('/helpful') ? 'HelpfulRequest' : path.endsWith('/report') ? 'ReportRequest' : 'VoteRequest';
    expect(validate(schema, body)).toEqual([]);
  }
});

test('an unreadable link is a 422 with its reason', async () => {
  await expect(anon().check({ url: f.urls.unreadable })).rejects.toMatchObject({ status: 422, code: 'post_unreadable', reason: 'private' });
});

test('a link X didn’t answer for is a 422 with reason unavailable (04b, API v1.3)', async () => {
  await expect(anon().check({ url: f.urls.unavailable })).rejects.toMatchObject({ status: 422, code: 'post_unreadable', reason: 'unavailable' });
});

test('feedback on a post with no result is a 404', async () => {
  await expect(anon().helpful('x:1845000000000000099', true)).rejects.toMatchObject({ status: 404, code: 'not_found' });
});

test('a post with no result is a 404 (22b)', async () => {
  await expect(anon().getPost('x:1845000000000000099')).rejects.toMatchObject({ status: 404, code: 'not_found' });
});
