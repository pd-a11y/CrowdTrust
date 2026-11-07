// Mock of docs/api/openapi.yaml for development: `npm run mock` in web/. Node built-ins only.
import { createHash } from 'node:crypto';
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http';
import { pathToFileURL } from 'node:url';
import type { CheckRequest, Result, Vote } from '../src/api/types.ts';
import * as f from './fixtures.ts';

const port = Number(process.env.MOCK_PORT ?? 4010);

/** `reasons_pending` and `not_searched` play the v1.3 states (09b, 12b); the first two reads of Sample B come back without reasons. */
type Scenario = 'normal' | 'busy' | 'rate_limited' | 'after_fact_check' | 'reasons_pending' | 'not_searched';
let scenario: Scenario = 'normal';
let reads = 0;
const votes = new Map<string, Vote>();
const checked = new Set<string>();

export function textPostId(text: string): string {
  const t = text.normalize('NFC').replace(/\u200b|\u200c|\u200d|\ufeff/g, '').split(/\s+/).filter(Boolean).join(' ');
  return `text:${createHash('sha256').update(t, 'utf8').digest('hex')}`;
}

function sampleB(signedIn: boolean): Result {
  if (scenario === 'after_fact_check') return f.b14();
  if (scenario === 'not_searched') return f.b13NotSearched(signedIn);
  if (scenario === 'reasons_pending') return reads++ < 2 ? f.b12Pending(signedIn) : f.b12(signedIn);
  return f.b13(signedIn);
}

const byId = (signedIn: boolean): Record<string, () => Result> => ({
  [f.ids.b]: () => sampleB(signedIn),
  [f.ids.a]: f.a13,
  [f.ids.c]: f.c13,
  [f.ids.d]: f.d13,
  [f.ids.pasted]: f.pasted13,
});

function withUser(result: Result, signedIn: boolean): Result {
  const vote = votes.get(result.post.post_id);
  if (!result.crowd || !signedIn) return result;
  if (!vote) return { ...result, crowd: { ...result.crowd, can_vote: result.crowd.cannot_vote_reason !== 'verdict_published', cannot_vote_reason: result.crowd.cannot_vote_reason === 'signed_out' ? null : result.crowd.cannot_vote_reason } };
  const voted = f.b13Voted();
  return { ...result, reasons: result.score?.basis === 'blended' ? voted.reasons : result.reasons, crowd: { ...voted.crowd, user_vote: vote, cannot_vote_reason: result.crowd.cannot_vote_reason === 'verdict_published' ? 'verdict_published' : 'already_voted' } };
}

const UNAVAILABLE_ID = /\/status\/1845567890123456789$/;

function lookup(req: CheckRequest, signedIn: boolean): Result | { status: number; code: string; reason?: string } {
  if (req.text !== undefined) {
    const id = textPostId(req.text);
    const base = f.pasted13();
    return { ...base, post: { ...base.post, post_id: id, text: req.text } };
  }
  const url = req.url ?? '';
  const match = /^https:\/\/(?:mobile\.)?(?:x|twitter)\.com\/[^/]+\/status\/(\d+)/.exec(url);
  if (!match) return { status: 422, code: 'post_unreadable', reason: 'unsupported_link' };
  if (UNAVAILABLE_ID.test(url)) return { status: 422, code: 'post_unreadable', reason: 'unavailable' };
  const make = byId(signedIn)[`x:${match[1]}`];
  if (make) {
    const result = make();
    if (req.override_gate && result.gate.status !== 'pass') {
      const scored = f.pasted13();
      return { ...scored, post: result.post, gate: { ...result.gate, overridden: true } };
    }
    return result;
  }
  if (req.page_text) {
    const base = f.pasted13();
    return { ...base, post: { ...base.post, post_id: `x:${match[1]}`, source: 'x', read_via: 'page_text', url, text: req.page_text } };
  }
  return { status: 422, code: 'post_unreadable', reason: 'private' };
}

function send(res: ServerResponse, status: number, body?: unknown, headers: Record<string, string> = {}) {
  res.writeHead(status, { 'Content-Type': 'application/json', ...headers });
  res.end(body === undefined ? undefined : JSON.stringify(body));
}

const error = (res: ServerResponse, status: number, code: string, extra: Record<string, unknown> = {}) =>
  send(res, status, { code, message: `Mock: ${code}.`, reason: null, retry_after: null, ...extra });

async function readJson(req: IncomingMessage): Promise<unknown> {
  let raw = '';
  for await (const chunk of req) raw += chunk;
  return raw ? JSON.parse(raw) : undefined;
}

// Any Bearer token counts as signed in: fake sign-in or a real Firebase token (docs/setup/firebase.md). Nothing is verified here.
const tokenOf = (req: IncomingMessage) => /^Bearer (\S+)$/.exec(req.headers.authorization ?? '')?.[1] ?? null;

export const server = createServer(async (req, res) => {
  res.setHeader('Access-Control-Allow-Origin', req.headers.origin ?? '*');
  res.setHeader('Access-Control-Allow-Headers', 'Authorization, Content-Type');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS');
  if (req.method === 'OPTIONS') return send(res, 204);

  const url = new URL(req.url ?? '/', 'http://localhost');
  const path = decodeURIComponent(url.pathname);
  const signedIn = tokenOf(req) !== null;
  const route = `${req.method} ${path.replace(/^\/posts\/[^/]+/, '/posts/{id}').replace(/^\/checks\/.+/, '/checks/{id}')}`;
  const postId = /^\/posts\/([^/]+)/.exec(path)?.[1] ?? '';

  switch (route) {
    case 'GET /__mock/scenario':
      scenario = (url.searchParams.get('name') as Scenario) ?? 'normal';
      reads = 0;
      votes.clear();
      return send(res, 200, { scenario });
    case 'POST /checks': {
      if (scenario === 'busy') return error(res, 503, 'service_unavailable', { retry_after: 30 });
      if (scenario === 'rate_limited') return error(res, 429, 'rate_limited', { retry_after: 120 });
      const found = lookup((await readJson(req)) as CheckRequest, signedIn);
      if ('code' in found) return error(res, found.status, found.code, { reason: found.reason ?? null });
      const fromCache = checked.has(found.post.post_id);
      if (!fromCache) await new Promise((r) => setTimeout(r, Number(process.env.MOCK_DELAY_MS ?? 2500)));
      checked.add(found.post.post_id);
      return send(res, 200, { check_id: `chk_${checked.size}`, post_id: found.post.post_id, status: 'done', from_cache: fromCache, result: withUser(found, signedIn) });
    }
    case 'GET /checks/{id}':
      return error(res, 404, 'not_found');
    case 'GET /posts/{id}': {
      const make = byId(signedIn)[postId];
      return make ? send(res, 200, withUser(make(), signedIn)) : error(res, 404, 'not_found');
    }
    case 'GET /posts/{id}/history': {
      const h = postId === f.ids.b ? (scenario === 'after_fact_check' ? f.history.b14 : f.history.b13) : postId === f.ids.a ? f.history.a13 : postId === f.ids.pasted ? f.history.pasted13 : null;
      return h ? send(res, 200, h) : error(res, 404, 'not_found');
    }
    case 'POST /posts/{id}/vote': {
      if (!signedIn) return error(res, 401, 'unauthorized');
      if (votes.has(postId)) return error(res, 409, 'already_voted');
      const { vote } = (await readJson(req)) as { vote: Vote };
      votes.set(postId, vote);
      const voted = f.b13Voted();
      return send(res, 200, { ...voted, post_id: postId, vote, crowd: { ...voted.crowd, user_vote: vote } });
    }
    case 'POST /posts/{id}/helpful':
    case 'POST /posts/{id}/report': {
      if (!byId(signedIn)[postId] && !checked.has(postId)) return error(res, 404, 'not_found');
      const body = (await readJson(req)) as Record<string, unknown> | undefined;
      const valid = route.endsWith('/helpful') ? typeof body?.helpful === 'boolean' : ['fact_check', 'link', 'other'].includes(String(body?.problem));
      return valid ? send(res, 204) : error(res, 400, 'invalid_request');
    }
    case 'GET /me':
      return signedIn ? send(res, 200, f.user()) : error(res, 401, 'unauthorized');
    case 'DELETE /me':
      return signedIn ? send(res, 204) : error(res, 401, 'unauthorized');
    case 'GET /me/votes':
      return signedIn ? send(res, 200, f.myVotes()) : error(res, 401, 'unauthorized');
    case 'GET /needs-votes':
      return signedIn ? send(res, 200, f.needsVotes()) : error(res, 401, 'unauthorized');
    default:
      return error(res, 404, 'not_found');
  }
});

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  server.listen(port, () => console.log(`CrowdTrust mock API on http://localhost:${port}`));
}
