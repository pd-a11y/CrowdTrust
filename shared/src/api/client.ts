import { ApiError, errorFrom } from './errors';
import type { Check, CheckRequest, ConsentRequest, Explanation, FeedbackRequest, History, NeedsVotesList, PostId, Progress, ReportRequest, Result, User, Vote, VoteList, VoteResult } from './types';

/** Current Firebase ID token, or null when signed out. */
export type TokenSource = () => Promise<string | null>;

export interface ApiOptions {
  baseUrl: string;
  token: TokenSource;
  fetch?: typeof fetch;
  pollMs?: number;
}

export interface CheckOptions {
  signal?: AbortSignal;
  onProgress?: (progress: Progress) => void;
}

type Auth = 'none' | 'optional' | 'required';

const enc = (id: PostId) => encodeURIComponent(id);

export function createApi({ baseUrl, token, fetch: f = globalThis.fetch.bind(globalThis), pollMs = 1000 }: ApiOptions) {
  async function request(method: string, path: string, auth: Auth, body?: unknown, signal?: AbortSignal): Promise<Response> {
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (auth !== 'none') {
      const t = await token();
      if (t) headers.Authorization = `Bearer ${t}`;
      else if (auth === 'required') throw new ApiError(401, 'unauthorized');
    }
    let res: Response;
    try {
      res = await f(new URL(path.slice(1), baseUrl.endsWith('/') ? baseUrl : `${baseUrl}/`), {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal,
      });
    } catch {
      throw new ApiError(0, signal?.aborted ? 'aborted' : 'network');
    }
    if (!res.ok && res.status !== 202) throw await errorFrom(res);
    return res;
  }

  const json = async <T>(res: Response) => (await res.json()) as T;

  /** A status this version doesn't know, or a finished check without its result, is an answer it can't show (20e). */
  function done(check: Check): Result {
    if (check.status === 'done' && check.result) return check.result as Result;
    if (check.status === 'failed') throw new ApiError(200, check.error?.code ?? 'service_unavailable', check.error?.reason ?? null, check.error?.retry_after ?? null);
    throw new ApiError(200, 'unknown');
  }

  const wait = (ms: number, signal?: AbortSignal) =>
    new Promise<void>((resolve, reject) => {
      const t = setTimeout(resolve, ms);
      signal?.addEventListener('abort', () => (clearTimeout(t), reject(new ApiError(0, 'aborted'))), { once: true });
    });

  return {
    /** POST /checks; on 202, polls GET /checks/{id} until done (FR-CL-6). */
    async check(req: CheckRequest, { signal, onProgress }: CheckOptions = {}): Promise<{ result: Result; fromCache: boolean }> {
      let check = await json<Check>(await request('POST', '/checks', 'optional', req, signal));
      while (check.status === 'running') {
        if (check.progress) onProgress?.(check.progress);
        await wait(pollMs, signal);
        check = await json<Check>(await request('GET', `/checks/${encodeURIComponent(check.check_id)}`, 'optional', undefined, signal));
      }
      return { result: done(check), fromCache: check.from_cache ?? false };
    },
    getPost: async (id: PostId) => json<Result>(await request('GET', `/posts/${enc(id)}`, 'optional')),
    getHistory: async (id: PostId) => json<History>(await request('GET', `/posts/${enc(id)}/history`, 'none')),
    /**
     * Which words mattered (system design B.6): no sign-in; worked out and saved on the first request. Errors: 404
     * not_found, 429 rate_limited and 503 service_unavailable, both with retry_after.
     */
    explanation: async (id: PostId, { signal }: { signal?: AbortSignal } = {}) => json<Explanation>(await request('GET', `/posts/${enc(id)}/explanation`, 'none', undefined, signal)),
    vote: async (id: PostId, vote: Vote) => json<VoteResult>(await request('POST', `/posts/${enc(id)}/vote`, 'required', { vote })),
    /** FR-CL-7: Was this explanation helpful? Kept only for user-test participants, by participant number; it never changes a score. */
    helpful: async (id: PostId, helpful: boolean) => void (await request('POST', `/posts/${enc(id)}/feedback`, 'optional', { helpful } satisfies FeedbackRequest)),
    /** FR-CL-8: Report a problem, kept for the team. */
    report: async (id: PostId, report: ReportRequest) => void (await request('POST', `/posts/${enc(id)}/reports`, 'optional', report)),
    getMe: async () => json<User>(await request('GET', '/me', 'required')),
    /** System design 4.1.7: the version of the privacy notice the user agreed to, recorded with the server's time. */
    recordConsent: async (version: string) => void (await request('POST', '/me/consent', 'required', { version } satisfies ConsentRequest)),
    deleteMe: async () => void (await request('DELETE', '/me', 'required')),
    listMyVotes: async () => json<VoteList>(await request('GET', '/me/votes', 'required')),
    listNeedsVotes: async () => json<NeedsVotesList>(await request('GET', '/needs-votes', 'required')),
  };
}

export type Api = ReturnType<typeof createApi>;
