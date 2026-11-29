import { ApiError, errorFrom } from './errors';
import type { Check, CheckRequest, ConsentRequest, Explanation, FeedbackRequest, History, NeedsVotesList, PostId, Progress, ReportRequest, Result, User, Vote, VoteList, VoteResult } from './types';

/** Current Firebase ID token, or null when signed out. */
export type TokenSource = () => Promise<string | null>;

/** System design 4.1.3: every request names the client's version, so the logs can be told apart by client version. */
export const CLIENT_VERSION_HEADER = 'X-Client-Version';

/** Table 4.10 and appendix B.13: how often the client failed to recognise a post, reported with its next request. */
export const RECOGNITION_FAILURES_HEADER = 'X-Client-Recognition-Failures';

/** The contract takes a whole number from 1 to 99; the rest waits for the next request. */
const MAX_REPORTED = 99;

/** Where the client keeps its recognition failures until a request has reported them (the extension's storage). */
export interface RecognitionFailures {
  /** How many failures are waiting to be reported. */
  waiting(): Promise<number>;
  /** The server answered a request that reported this many, so they are no longer waiting. */
  reported(count: number): Promise<void>;
}

export interface ApiOptions {
  baseUrl: string;
  token: TokenSource;
  fetch?: typeof fetch;
  pollMs?: number;
  /** Sent in X-Client-Version with every request, such as `extension-0.1.0` or `web-1a2b3c4`; without it, no header. */
  clientVersion?: string;
  /** Without it, no request reports recognition failures (the website has no recognition, only the paste box). */
  recognitionFailures?: RecognitionFailures;
}

export interface CheckOptions {
  signal?: AbortSignal;
  onProgress?: (progress: Progress) => void;
}

type Auth = 'none' | 'optional' | 'required';

const enc = (id: PostId) => encodeURIComponent(id);

export function createApi({ baseUrl, token, fetch: f = globalThis.fetch.bind(globalThis), pollMs = 1000, clientVersion, recognitionFailures }: ApiOptions) {
  // True while a request that reports failures is on its way, so two requests sent together never report the same ones.
  let reporting = false;

  /** How many failures this request reports: 0 when there is no source, none waiting, or another report on its way. */
  async function failuresToReport(): Promise<number> {
    if (!recognitionFailures || reporting) return 0;
    reporting = true; // Before the first await, so a request sent in the same moment sees it.
    let waiting = 0;
    try {
      waiting = await recognitionFailures.waiting();
    } catch {
      // Storage that can't be read never stops a request: it goes without the header.
    }
    const count = Number.isInteger(waiting) && waiting > 0 ? Math.min(waiting, MAX_REPORTED) : 0;
    if (count === 0) reporting = false;
    return count;
  }

  /** After a report: an answer of any status means the server logged it; no answer means it is sent again next time. */
  async function settleReport(count: number, answered: boolean): Promise<void> {
    if (count === 0) return;
    try {
      if (answered) await recognitionFailures?.reported(count);
    } catch {
      // Storage that can't be written never changes the request's result; the count is reported again.
    } finally {
      reporting = false;
    }
  }

  async function request(method: string, path: string, auth: Auth, body?: unknown, signal?: AbortSignal): Promise<Response> {
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (clientVersion) headers[CLIENT_VERSION_HEADER] = clientVersion;
    if (auth !== 'none') {
      const t = await token();
      if (t) headers.Authorization = `Bearer ${t}`;
      else if (auth === 'required') throw new ApiError(401, 'unauthorized');
    }
    const failures = await failuresToReport();
    if (failures > 0) headers[RECOGNITION_FAILURES_HEADER] = String(failures);
    let res: Response;
    try {
      res = await f(new URL(path.slice(1), baseUrl.endsWith('/') ? baseUrl : `${baseUrl}/`), {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal,
      });
    } catch {
      await settleReport(failures, false);
      throw new ApiError(0, signal?.aborted ? 'aborted' : 'network');
    }
    await settleReport(failures, true);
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
