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

/** Appendix B.4: a request is sent again at most three times; the waits start at 1 s and double, each with random jitter. */
const MAX_RETRIES = 3;
const BACKOFF_MS = 1000;

/** The most one request waits for `retry_after` in all: what those three waits come to. After a longer one the reader tries again. */
const RETRY_AFTER_MAX_MS = 7000;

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
  /** A running check is polled for this long at most (system design 4.1.3). */
  pollLimitMs?: number;
  /** A number from 0 (included) to 1 (excluded): the jitter of the waits between retries. */
  random?: () => number;
  /** The waits between retries and between polls; it rejects with `aborted` as soon as the signal is aborted. */
  pause?: (ms: number, signal?: AbortSignal) => Promise<void>;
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

interface RequestOptions {
  body?: unknown;
  signal?: AbortSignal;
  /** Sent again by itself when the service is busy or can't be reached (appendix B.4): idempotent requests only. */
  retry?: boolean;
  /** No retry goes out after this moment. */
  until?: number;
}

/** Ends at once when the signal is aborted, or was before; one that ends by itself leaves nothing on the signal. */
const timer = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    if (signal?.aborted) return reject(new ApiError(0, 'aborted'));
    const aborted = () => {
      clearTimeout(t);
      reject(new ApiError(0, 'aborted'));
    };
    const t = setTimeout(() => {
      signal?.removeEventListener('abort', aborted);
      resolve();
    }, ms);
    signal?.addEventListener('abort', aborted, { once: true });
  });

const enc = (id: PostId) => encodeURIComponent(id);

export function createApi({
  baseUrl,
  token,
  fetch: f = globalThis.fetch.bind(globalThis),
  pollMs = 1000,
  pollLimitMs = 30_000,
  random = Math.random,
  pause = timer,
  clientVersion,
  recognitionFailures,
}: ApiOptions) {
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

  async function attempt(method: string, path: string, auth: Auth, { body, signal }: RequestOptions): Promise<Response> {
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
      signal?.throwIfAborted(); // Called off while the token or the failures were read: nothing is sent.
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

  /**
   * How long to wait before a request that failed is sent again, or null when it isn't (appendix B.4). An answered 429 or
   * 503 says how long in `retry_after`, which is waited out when it fits in what is left of the 7 s. One that doesn't say,
   * the platform's own and a request that got no answer wait about 1, 2 and 4 s, so that clients refused together don't
   * come back together. The website sees the platform's 429 as no answer, because it carries no CORS headers.
   */
  function retryWait(error: unknown, retries: number, waitedMs: number): { ms: number; told: boolean } | null {
    if (!(error instanceof ApiError) || retries >= MAX_RETRIES) return null;
    const busy = error.status === 429 || error.status === 503;
    if (!busy && error.code !== 'network') return null;
    if (busy && !error.platform && error.retryAfter !== null) {
      const ms = error.retryAfter * 1000;
      return waitedMs + ms <= RETRY_AFTER_MAX_MS ? { ms, told: true } : null;
    }
    // The browser itself says it is offline: the reader is told at once (20d).
    if (!busy && globalThis.navigator?.onLine === false) return null;
    return { ms: BACKOFF_MS * 2 ** retries * (0.5 + random()), told: false };
  }

  /** Sends a request, and again as `retry` allows. Each attempt reads the token and the failures to report anew. */
  async function request(method: string, path: string, auth: Auth, options: RequestOptions = {}): Promise<Response> {
    const { signal, retry = false, until = Infinity } = options;
    let waitedMs = 0;
    for (let retries = 0; ; retries++) {
      try {
        return await attempt(method, path, auth, options);
      } catch (e) {
        const wait = retry ? retryWait(e, retries, waitedMs) : null;
        if (!wait || Date.now() + wait.ms > until) throw e;
        if (wait.told) waitedMs += wait.ms;
        await pause(wait.ms, signal);
        // A timer can come late, as after the computer has slept.
        if (Date.now() > until) throw e;
      }
    }
  }

  const json = async <T>(res: Response) => (await res.json()) as T;

  /** A status this version doesn't know, or a finished check without its result, is an answer it can't show (20e). */
  function done(check: Check): Result {
    if (check.status === 'done' && check.result) return check.result as Result;
    if (check.status === 'failed') throw new ApiError(200, check.error?.code ?? 'service_unavailable', check.error?.reason ?? null, check.error?.retry_after ?? null);
    throw new ApiError(200, 'unknown');
  }

  return {
    /**
     * POST /checks; on 202, polls GET /checks/{id} until done (FR-CL-6), for at most 30 s from the first answer that says
     * the check is running. No poll goes out after that: one that is out still counts, and then the check is given up as
     * busy, with Try again (system design 4.1.3, 4.2.2).
     */
    async check(req: CheckRequest, { signal, onProgress }: CheckOptions = {}): Promise<{ result: Result; fromCache: boolean }> {
      let check = await json<Check>(await request('POST', '/checks', 'optional', { body: req, signal, retry: true }));
      const until = Date.now() + pollLimitMs;
      while (check.status === 'running') {
        if (check.progress) onProgress?.(check.progress);
        const left = until - Date.now();
        await pause(Math.max(0, Math.min(pollMs, left)), signal);
        if (left < pollMs || Date.now() > until) throw new ApiError(0, 'service_unavailable');
        check = await json<Check>(await request('GET', `/checks/${encodeURIComponent(check.check_id)}`, 'optional', { signal, retry: true, until }));
      }
      return { result: done(check), fromCache: check.from_cache ?? false };
    },
    /** `retry: false` reads it once, for a read nobody is told of. */
    getPost: async (id: PostId, { retry = true, signal }: { retry?: boolean; signal?: AbortSignal } = {}) =>
      json<Result>(await request('GET', `/posts/${enc(id)}`, 'optional', { retry, signal })),
    getHistory: async (id: PostId) => json<History>(await request('GET', `/posts/${enc(id)}/history`, 'none')),
    /**
     * Which words mattered (system design B.6): no sign-in; worked out and saved on the first request. Errors: 404
     * not_found, 429 rate_limited and 503 service_unavailable, both with retry_after.
     */
    explanation: async (id: PostId, { signal }: { signal?: AbortSignal } = {}) => json<Explanation>(await request('GET', `/posts/${enc(id)}/explanation`, 'none', { signal })),
    vote: async (id: PostId, vote: Vote) => json<VoteResult>(await request('POST', `/posts/${enc(id)}/vote`, 'required', { body: { vote }, retry: true })),
    /** FR-CL-7: Was this explanation helpful? Kept only for user-test participants, by participant number; it never changes a score. */
    helpful: async (id: PostId, helpful: boolean) => void (await request('POST', `/posts/${enc(id)}/feedback`, 'optional', { body: { helpful } satisfies FeedbackRequest })),
    /** FR-CL-8: Report a problem, kept for the team. */
    report: async (id: PostId, report: ReportRequest) => void (await request('POST', `/posts/${enc(id)}/reports`, 'optional', { body: report })),
    /** Read once, for a vote that goes on without it; `retry: true` is for the account page, which has a line to show. */
    getMe: async ({ retry = false }: { retry?: boolean } = {}) => json<User>(await request('GET', '/me', 'required', { retry })),
    /** System design 4.1.7: the version of the privacy notice the user agreed to, recorded with the server's time. */
    recordConsent: async (version: string) => void (await request('POST', '/me/consent', 'required', { body: { version } satisfies ConsentRequest, retry: true })),
    deleteMe: async () => void (await request('DELETE', '/me', 'required')),
    listMyVotes: async () => json<VoteList>(await request('GET', '/me/votes', 'required', { retry: true })),
    listNeedsVotes: async () => json<NeedsVotesList>(await request('GET', '/needs-votes', 'required', { retry: true })),
  };
}

export type Api = ReturnType<typeof createApi>;
