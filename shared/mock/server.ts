// Mock of docs/api/openapi.yaml for development: `npm run mock` in web/. Node built-ins only.
import { createHash } from 'node:crypto';
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http';
import { pathToFileURL } from 'node:url';
import type { CheckRequest, History, Result, User, Vote, VoteList } from '../src/api/types.ts';
import * as f from './fixtures.ts';

const port = Number(process.env.MOCK_PORT ?? 4010);

/**
 * `GET /__mock/scenario?name=` picks one; each plays a state of the UI package (shared/README.md, `mock/`).
 * - `normal`: the samples as drawn; `busy` (20), `rate_limited` (20b), `check_failed` (20c), `no_connection` (20d) and
 *   `unknown_answer` (20e) fail every check; `slow` keeps a check running (06b) until another scenario is picked.
 * - `after_fact_check` (13, 18), `after_correction` (the day that fact-check was taken off the post again; system
 *   design 4.2.5, API v1.7), `not_searched` (12b) and `author_removed` (09e, 09f) change Sample B's result;
 *   `high_weight` (10c) and `rechecks_ended` (12c) change Sample D's.
 * - Which words mattered (16f to 16h; 22j to 22l): `words_unavailable` answers every post with no word details,
 *   `words_busy` with 503 and `words_rate_limited` with 429; checks and results are as in `normal`.
 * - The account and its votes (system design 4.1.6.8) are the reader's on 14 Oct (19, 19c, 26). `new_account` is the
 *   reader on 13 Oct, before the first vote (19e, 19c3, 26c, and 16 after a vote); `votes_settled` is the reader on
 *   20 Nov (19f, 19c2, 26d), with Samples B and D as they are then (13, 12c).
 * - The account has agreed to the privacy notice in every scenario but `no_consent` (14b before a vote): there the
 *   account is new, `GET /me` answers `privacy_notice_version: null` and a vote is 403 `consent_required` until
 *   `POST /me/consent` arrives; picking a scenario resets it.
 * - The clients' own retries (system design 4.1.3, B.4): `platform_busy` answers the first two requests after it is
 *   picked as the hosting platform does when no instance is free, 429 with no body and no CORS headers, and
 *   `platform_full` every request; `busy_once` answers the first request with 503 and `retry_after` 1. The rest is as in
 *   `normal`. `vote_slow` answers a vote after 2 s.
 * `GET /__mock/requests` counts the API's requests by method and path, and `DELETE /__mock/requests` starts again.
 */
export const SCENARIOS = [
  'normal',
  'busy',
  'rate_limited',
  'check_failed',
  'no_connection',
  'unknown_answer',
  'slow',
  'after_fact_check',
  'after_correction',
  'not_searched',
  'author_removed',
  'high_weight',
  'rechecks_ended',
  'words_unavailable',
  'words_busy',
  'words_rate_limited',
  'new_account',
  'votes_settled',
  'no_consent',
  'platform_busy',
  'platform_full',
  'busy_once',
  'vote_slow',
] as const;
type Scenario = (typeof SCENARIOS)[number];

let scenario: Scenario = 'normal';
const votes = new Map<string, Vote>();
/** Every result the mock has answered a check with, by post ID, so GET /posts/{id} can read it again (pasted texts too). */
const checked = new Map<string, Result>();
/** Checks still running in `slow`, by check ID. */
const running = new Map<string, Result>();
/** Posts whose word details were worked out since the scenario was picked: later asks read what was saved (B.6). */
const explained = new Set<string>();
/** The version of the privacy notice the mock's account agreed to (system design 4.1.7); null in `no_consent` until it agrees. */
const NOTICE_VERSION = '1';
let agreed: string | null = NOTICE_VERSION;
let checks = 0;
/** The requests since the scenario was picked, which `platform_busy` and `busy_once` go by. */
let played = 0;
/** Every request of the API by method and path, such as `POST /checks`, until a test resets it; preflights aren't counted. */
const requests = new Map<string, number>();

const sha256 = (text: string) => createHash('sha256').update(text, 'utf8').digest('hex');
const delay = () => new Promise((r) => setTimeout(r, Number(process.env.MOCK_DELAY_MS ?? 2500)));

export function textPostId(text: string): string {
  const t = text.normalize('NFC').replace(/\u200b|\u200c|\u200d|\ufeff/g, '').split(/\s+/).filter(Boolean).join(' ');
  return `text:${createHash('sha256').update(t, 'utf8').digest('hex')}`;
}

function sampleB(signedIn: boolean): Result {
  if (scenario === 'after_fact_check' || scenario === 'votes_settled') return f.b14();
  if (scenario === 'after_correction') return f.b14Corrected(signedIn);
  if (scenario === 'not_searched') return f.b13NotSearched(signedIn);
  if (scenario === 'author_removed') return f.b12Removed(signedIn);
  return f.b13(signedIn);
}

function sampleD(): Result {
  if (scenario === 'high_weight') return f.d14();
  if (scenario === 'rechecks_ended' || scenario === 'votes_settled') return f.d13Nov();
  return f.d13();
}

/** The reader's account and votes on the scenario's day: the two tell the same story. */
function reader(): { me: User; votes: VoteList } {
  if (scenario === 'new_account' || scenario === 'no_consent') return { me: f.user(), votes: { votes: [] } };
  if (scenario === 'votes_settled') return { me: f.user20Nov(), votes: f.myVotes20Nov() };
  return { me: f.user14(), votes: f.myVotes() };
}

const byId = (signedIn: boolean): Record<string, () => Result> => ({
  [f.ids.b]: () => sampleB(signedIn),
  [f.ids.a]: f.a13,
  [f.ids.c]: f.c13,
  [f.ids.d]: sampleD,
  [f.ids.pasted]: f.pasted13,
});

/** The post's own state, which every reader is told before anything of their own (API v1.7): a verdict is published, or a correction pauses voting for the day. */
const takesNoVotes = (reason: string | null | undefined): boolean => reason === 'verdict_published' || reason === 'voting_paused';

function withUser(result: Result, signedIn: boolean): Result {
  const vote = votes.get(result.post.post_id);
  if (!result.crowd || !signedIn) return result;
  const reason = result.crowd.cannot_vote_reason;
  if (!vote) return { ...result, crowd: { ...result.crowd, can_vote: !takesNoVotes(reason), cannot_vote_reason: reason === 'signed_out' ? null : reason } };
  const voted = f.b13Voted();
  return {
    ...result,
    reasons: result.score?.basis === 'blended' ? voted.reasons : result.reasons,
    crowd: { ...voted.crowd, user_vote: vote, cannot_vote_reason: takesNoVotes(reason) ? reason : 'already_voted', voting_reopens_on: result.crowd.voting_reopens_on },
  };
}

const UNAVAILABLE_ID = /\/status\/1845567890123456789$/;
const PRIVATE_ID = /\/status\/1845345678901234567$/;

type Failure = { status: number; code: string; reason?: string };

/** A text checked on its own: pasted, or the page text of a link X did not answer for. Its id is the text's. */
function textResult(text: string, readVia: 'pasted' | 'page_text'): Result {
  const base = f.pasted13();
  return { ...base, post: { ...base.post, post_id: textPostId(text), read_via: readVia, text } };
}

/**
 * A link to a post the mock knows gives its sample; the private post's, private (04c), with its page text discarded;
 * any other link, unsupported_link (04d). X answers the mock for no other post: with the page text the extension
 * sent, that text is checked as pasted text, and the answer is the text's, under the text's id, never the link's
 * (system design 4.1.3, table 4.9). Without it, Sample D's other link is X not responding (04b) and any other post
 * is deleted (04).
 */
function lookup(req: CheckRequest, signedIn: boolean): Result | Failure {
  if (req.text !== undefined) return textResult(req.text, 'pasted');
  const url = req.url ?? '';
  const match = /^https:\/\/(?:mobile\.)?(?:x|twitter)\.com\/[^/]+\/status\/(\d+)/.exec(url);
  if (!match) return { status: 422, code: 'post_unreadable', reason: 'unsupported_link' };
  if (PRIVATE_ID.test(url)) return { status: 422, code: 'post_unreadable', reason: 'private' };
  const make = byId(signedIn)[`x:${match[1]}`];
  if (make) {
    const result = make();
    if (req.override_gate && result.gate.status !== 'pass') {
      const scored = f.pasted13();
      return { ...scored, post: result.post, gate: { ...result.gate, overridden: true } };
    }
    return result;
  }
  if (req.page_text) return textResult(req.page_text, 'page_text');
  return { status: 422, code: 'post_unreadable', reason: UNAVAILABLE_ID.test(url) ? 'unavailable' : 'deleted' };
}

/** A post's result now: the sample in this scenario, or what an earlier check of it answered. */
const stored = (postId: string, signedIn: boolean): Result | null => byId(signedIn)[postId]?.() ?? checked.get(postId) ?? null;

function historyFor(postId: string): History | null {
  if (postId === f.ids.b) {
    if (scenario === 'after_fact_check' || scenario === 'votes_settled') return f.history.b14;
    if (scenario === 'after_correction') return f.history.b14Corrected;
    return scenario === 'author_removed' ? f.history.b12Removed : f.history.b13;
  }
  if (postId === f.ids.a) return f.history.a13;
  if (postId === f.ids.pasted) return f.history.pasted13;
  const result = checked.get(postId);
  if (!result?.score) return null;
  // Any other checked post: its one entry, first checked, on chain, as for the pasted sample (22f).
  const first = f.history.pasted13.entries[0]!;
  return { post_id: postId, post_key: f.history.pasted13.post_key, entries: [{ ...first, after: result.score.trust_index, machine: result.machine?.m ?? result.score.trust_index }] };
}

function send(res: ServerResponse, status: number, body?: unknown, headers: Record<string, string> = {}) {
  res.writeHead(status, { 'Content-Type': 'application/json', ...headers });
  res.end(body === undefined ? undefined : JSON.stringify(body));
}

/** An error that says how long to wait also says so in Retry-After, as the service's do. */
const error = (res: ServerResponse, status: number, code: string, extra: { reason?: string | null; retry_after?: number } = {}) =>
  send(res, status, { code, message: `Mock: ${code}.`, reason: null, retry_after: null, ...extra }, extra.retry_after === undefined ? {} : { 'Retry-After': String(extra.retry_after) });

/** The hosting platform's 429: the request never reached the service, so there is no Error object and there are no CORS headers (B.4). */
function refuse(res: ServerResponse) {
  for (const name of res.getHeaderNames()) res.removeHeader(name);
  res.writeHead(429);
  res.end();
}

async function readJson(req: IncomingMessage): Promise<unknown> {
  let raw = '';
  for await (const chunk of req) raw += chunk;
  return raw ? JSON.parse(raw) : undefined;
}

// Any Bearer token counts as signed in: fake sign-in or a real Firebase token (docs/setup/firebase.md). Nothing is verified here.
const tokenOf = (req: IncomingMessage) => /^Bearer (\S+)$/.exec(req.headers.authorization ?? '')?.[1] ?? null;

const PROGRESS = { stage: 'scoring', typical_seconds: 10 } as const;

export const server = createServer(async (req, res) => {
  res.setHeader('Access-Control-Allow-Origin', req.headers.origin ?? '*');
  // The clients' version and their recognition failures (system design 4.1.3, table 4.10), allowed as the real service does.
  res.setHeader('Access-Control-Allow-Headers', 'Authorization, Content-Type, X-Client-Version, X-Client-Recognition-Failures');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS');
  res.setHeader('Access-Control-Expose-Headers', 'Location, Retry-After');
  if (req.method === 'OPTIONS') return send(res, 204);

  const url = new URL(req.url ?? '/', 'http://localhost');
  const path = decodeURIComponent(url.pathname);
  const signedIn = tokenOf(req) !== null;
  const route = `${req.method} ${path.replace(/^\/posts\/[^/]+/, '/posts/{id}').replace(/^\/checks\/.+/, '/checks/{id}')}`;
  const postId = /^\/posts\/([^/]+)/.exec(path)?.[1] ?? '';

  if (!path.startsWith('/__mock/')) {
    const request = `${req.method} ${path}`;
    requests.set(request, (requests.get(request) ?? 0) + 1);
    played++;
    if (scenario === 'platform_full' || (scenario === 'platform_busy' && played <= 2)) return refuse(res);
    if (scenario === 'busy_once' && played === 1) return error(res, 503, 'service_unavailable', { retry_after: 1 });
  }

  switch (route) {
    case 'GET /__mock/requests':
      return send(res, 200, Object.fromEntries(requests));
    case 'DELETE /__mock/requests':
      requests.clear();
      return send(res, 204);
    case 'GET /__mock/scenario': {
      // A name the mock doesn't know plays `normal`; the answer says which scenario is on.
      const name = url.searchParams.get('name') ?? 'normal';
      scenario = (SCENARIOS as readonly string[]).includes(name) ? (name as Scenario) : 'normal';
      votes.clear();
      explained.clear();
      played = 0;
      agreed = scenario === 'no_consent' ? null : NOTICE_VERSION;
      return send(res, 200, { scenario });
    }
    case 'POST /checks': {
      if (scenario === 'busy') return error(res, 503, 'service_unavailable', { retry_after: 30 });
      if (scenario === 'rate_limited') return error(res, 429, 'rate_limited', { retry_after: 60 });
      // 20d: the request never gets an answer.
      if (scenario === 'no_connection') return void req.socket.destroy();
      const found = lookup((await readJson(req)) as CheckRequest, signedIn);
      if ('code' in found) return error(res, found.status, found.code, { reason: found.reason ?? null });
      // 20c: three failed checks of this post under this model version, so the answer stands (system design B.2).
      if (scenario === 'check_failed') return error(res, 422, 'check_failed');
      const checkId = `chk_${++checks}`;
      // 20e: a status this version doesn't know.
      if (scenario === 'unknown_answer') return send(res, 200, { check_id: checkId, post_id: found.post.post_id, status: 'queued' });
      if (scenario === 'slow') {
        running.set(checkId, found);
        return send(res, 202, { check_id: checkId, post_id: found.post.post_id, status: 'running', progress: PROGRESS });
      }
      const fromCache = checked.has(found.post.post_id);
      if (!fromCache) await delay();
      checked.set(found.post.post_id, found);
      return send(res, 200, { check_id: checkId, post_id: found.post.post_id, status: 'done', from_cache: fromCache, result: withUser(found, signedIn) });
    }
    case 'GET /checks/{id}': {
      const checkId = path.slice('/checks/'.length);
      const found = running.get(checkId);
      if (!found) return error(res, 404, 'not_found');
      if (scenario === 'slow') return send(res, 200, { check_id: checkId, post_id: found.post.post_id, status: 'running', progress: PROGRESS });
      running.delete(checkId);
      checked.set(found.post.post_id, found);
      return send(res, 200, { check_id: checkId, post_id: found.post.post_id, status: 'done', from_cache: false, result: withUser(found, signedIn) });
    }
    case 'GET /posts/{id}': {
      const result = stored(postId, signedIn);
      return result ? send(res, 200, withUser(result, signedIn)) : error(res, 404, 'not_found');
    }
    case 'GET /posts/{id}/history': {
      const h = historyFor(postId);
      return h ? send(res, 200, h) : error(res, 404, 'not_found');
    }
    case 'GET /posts/{id}/explanation': {
      // Which words mattered (system design B.6): no sign-in. The words of the text that was scored, with that
      // score's model version and the text's SHA-256; a text outside the samples has none.
      if (scenario === 'words_busy') return error(res, 503, 'service_unavailable', { retry_after: 2 });
      if (scenario === 'words_rate_limited') return error(res, 429, 'rate_limited', { retry_after: 60 });
      const result = [stored(postId, signedIn), checked.get(postId)].find((r) => r?.score);
      if (!result?.score) return error(res, 404, 'not_found');
      const words = scenario === 'words_unavailable' ? null : f.wordsFor(result.post.text);
      // Worked out on the first ask, which takes as long as a check (16e), then saved; `unavailable` computes nothing.
      if (words && !explained.has(postId)) await delay();
      if (words) explained.add(postId);
      return send(res, 200, { status: words ? 'ready' : 'unavailable', words: words ?? [], model_version: result.score.model_version, text_sha256: sha256(result.post.text) });
    }
    case 'POST /posts/{id}/vote': {
      if (!signedIn) return error(res, 401, 'unauthorized');
      if (agreed === null) return error(res, 403, 'consent_required');
      // A published verdict closes voting and a correction pauses it for the day: 409 either way, before the vote is looked at.
      if (takesNoVotes(stored(postId, signedIn)?.crowd?.cannot_vote_reason)) return error(res, 409, 'voting_closed');
      if (votes.has(postId)) return error(res, 409, 'already_voted');
      const { vote } = (await readJson(req)) as { vote: Vote };
      votes.set(postId, vote);
      if (scenario === 'vote_slow') await new Promise((r) => setTimeout(r, 2000));
      const voted = f.b13Voted();
      return send(res, 200, { ...voted, post_id: postId, vote, crowd: { ...voted.crowd, user_vote: vote } });
    }
    case 'POST /posts/{id}/feedback':
    case 'POST /posts/{id}/reports': {
      if (!stored(postId, signedIn)) return error(res, 404, 'not_found');
      const body = (await readJson(req)) as Record<string, unknown> | undefined;
      const note = body?.note;
      // The contract's two bodies take these fields and no other.
      const fields = route.endsWith('/feedback') ? ['helpful'] : ['option', 'note'];
      const known = body !== undefined && Object.keys(body).every((key) => fields.includes(key));
      const valid = route.endsWith('/feedback')
        ? typeof body?.helpful === 'boolean'
        : ['different_claim', 'broken_link', 'other'].includes(String(body?.option)) && (note === undefined || (typeof note === 'string' && note.length <= 500));
      return known && valid ? send(res, 204) : error(res, 400, 'invalid_request');
    }
    case 'GET /me':
      return signedIn ? send(res, 200, { ...reader().me, privacy_notice_version: agreed }) : error(res, 401, 'unauthorized');
    case 'POST /me/consent': {
      if (!signedIn) return error(res, 401, 'unauthorized');
      const body = (await readJson(req)) as Record<string, unknown> | undefined;
      const valid = body !== undefined && Object.keys(body).length === 1 && body.version === NOTICE_VERSION;
      if (!valid) return error(res, 400, 'invalid_request');
      agreed = NOTICE_VERSION;
      return send(res, 204);
    }
    case 'DELETE /me':
      return signedIn ? send(res, 204) : error(res, 401, 'unauthorized');
    case 'GET /me/votes':
      return signedIn ? send(res, 200, reader().votes) : error(res, 401, 'unauthorized');
    case 'GET /needs-votes':
      return signedIn ? send(res, 200, f.needsVotes()) : error(res, 401, 'unauthorized');
    default:
      return error(res, 404, 'not_found');
  }
});

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  server.listen(port, () => console.log(`CrowdTrust mock API on http://localhost:${port}`));
}
