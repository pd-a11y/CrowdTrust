// The client's own retries (system design 4.1.3, appendix B.4) and how long it polls (4.1.3, 4.2.2). Every wait is on a
// fake clock, and a request's moment is the clock's when it goes out.
import { createApi, type Api, type ApiOptions, type RecognitionFailures } from './client';
import { ApiError } from './errors';
import type { Check } from './types';

type Answer = Response | Error | (() => Response | Error | Promise<Response>);

interface Sent {
  /** Seconds since the first request could go out. */
  at: number;
  method: string;
  path: string;
  auth: string | null;
  failures: string | null;
}

const json = (status: number, body: unknown, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } });
const busy = (retryAfter: number | null = null, headers = {}) => json(503, { code: 'service_unavailable', message: 'm', reason: null, retry_after: retryAfter }, headers);
const limited = (retryAfter: number | null = null, headers = {}) => json(429, { code: 'rate_limited', message: 'm', reason: null, retry_after: retryAfter }, headers);
const platform = (status = 429, headers = {}) => new Response(null, { status, headers });
const lost = () => new TypeError('Failed to fetch');
const result = { post: { post_id: 'x:1' } };
const doneCheck = () => json(200, { check_id: 'chk_01', post_id: 'x:1', status: 'done', from_cache: false, result });
const running = (status = 200) => json(status, { check_id: 'chk_01', post_id: 'x:1', status: 'running', progress: { stage: 'scoring', typical_seconds: 4.8 } } satisfies Check);

/** The middle of the jitter: the waits are 1, 2 and 4 s. */
const MIDDLE = () => 0.5;

/** The service gives these answers in turn, and then the last one for ever when it is a function. */
function setup(answers: Answer[], options: Partial<ApiOptions> = {}) {
  const sent: Sent[] = [];
  const start = Date.now();
  const left = [...answers];
  const f: typeof fetch = async (input, init) => {
    const headers = (init?.headers ?? {}) as Record<string, string>;
    sent.push({
      at: (Date.now() - start) / 1000,
      method: init?.method ?? 'GET',
      path: new URL(String(input)).pathname,
      auth: headers.Authorization ?? null,
      failures: headers['X-Client-Recognition-Failures'] ?? null,
    });
    const next = left.length === 1 && typeof left[0] === 'function' ? left[0] : left.shift();
    if (!next) throw new Error('a request the test does not expect');
    const answer = typeof next === 'function' ? await next() : next;
    if (answer instanceof Error) throw answer;
    return answer;
  };
  const api = createApi({ baseUrl: 'https://api.test', token: async () => 'tok', fetch: f, random: MIDDLE, ...options });
  return { api, sent, left, times: () => sent.map((s) => s.at) };
}

const later = (ms: number, answer: () => Response) => () => new Promise<Response>((r) => setTimeout(() => r(answer()), ms));

/** How a request ends, with the moment it did, to a hundredth of a second (a timer of 0 fires after 1 ms); no rejection is left unhandled while the clock runs. */
function outcome(pending: Promise<unknown>) {
  const start = Date.now();
  const ended: { at: number | null; value?: unknown; error?: unknown } = { at: null };
  const at = () => (ended.at = Math.round((Date.now() - start) / 10) / 100);
  pending.then(
    (value) => (at(), (ended.value = value)),
    (error: unknown) => (at(), (ended.error = error)),
  );
  return ended;
}

const run = (seconds: number) => vi.advanceTimersByTimeAsync(seconds * 1000);
const offline = (is: boolean) => vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(!is);

beforeEach(() => void vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('a 429 or 503 that says how long to wait', () => {
  test.each([
    ['503', busy(1)],
    ['429', limited(1)],
  ])('a %s is sent again after its retry_after, not before', async (_, answer) => {
    const { api, sent } = setup([answer, doneCheck()]);
    const check = outcome(api.check({ text: 'x' }));
    await vi.advanceTimersByTimeAsync(999);
    expect(sent).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(sent).toHaveLength(2);
    expect(check).toMatchObject({ at: 1, value: { result, fromCache: false } });
  });

  test('a conflict in the store (1 s) is sent again three times, then shown', async () => {
    const { api, times } = setup([busy(1), busy(1), busy(1), busy(1)]);
    const check = outcome(api.check({ text: 'x' }));
    await run(30);
    expect(times()).toEqual([0, 1, 2, 3]);
    expect(check).toMatchObject({ at: 3, error: { status: 503, code: 'service_unavailable', retryAfter: 1 } });
  });

  test('a busy service (5 s) is waited for once: twice would be over the 7 s', async () => {
    const { api, times } = setup([busy(5), busy(5)]);
    const check = outcome(api.check({ text: 'x' }));
    await run(30);
    expect(times()).toEqual([0, 5]);
    expect(check).toMatchObject({ at: 5, error: { code: 'service_unavailable', retryAfter: 5 } });
  });

  test('7 s fit, in one wait or in two', async () => {
    const one = setup([busy(7), doneCheck()]);
    const first = outcome(one.api.check({ text: 'x' }));
    await run(7);
    expect([one.times(), first.at]).toEqual([[0, 7], 7]);
    const two = setup([busy(3), limited(4), doneCheck()]);
    const second = outcome(two.api.check({ text: 'x' }));
    await run(7);
    expect([two.times(), second.at]).toEqual([[0, 3, 7], 7]);
  });

  test.each([
    ['8 s', busy(8), 'service_unavailable'],
    ['a minute’s rate limit', limited(60), 'rate_limited'],
    ['the maintenance mode', busy(300), 'service_unavailable'],
  ])('%s is shown at once: nothing is sent again by itself', async (_, answer, code) => {
    const { api, sent } = setup([answer]);
    const check = outcome(api.check({ text: 'x' }));
    await run(0);
    expect(check).toMatchObject({ at: 0, error: { code } });
    expect(vi.getTimerCount()).toBe(0);
    await run(400);
    expect(sent).toHaveLength(1);
  });

  test('the Retry-After header says it when the Error object doesn’t', async () => {
    const { api, times } = setup([busy(null, { 'Retry-After': '2' }), doneCheck()]);
    outcome(api.check({ text: 'x' }));
    await run(10);
    expect(times()).toEqual([0, 2]);
  });

  test('a long Retry-After header is kept with the error, for the reader’s own retry', async () => {
    const { api, sent } = setup([limited(null, { 'Retry-After': '60' })]);
    const check = outcome(api.check({ text: 'x' }));
    await run(0);
    expect(check.error).toMatchObject({ code: 'rate_limited', retryAfter: 60 });
    expect(sent).toHaveLength(1);
  });

  test('the Error object’s retry_after goes before the header’s', async () => {
    const { api, times } = setup([busy(1, { 'Retry-After': '6' }), doneCheck()]);
    outcome(api.check({ text: 'x' }));
    await run(10);
    expect(times()).toEqual([0, 1]);
  });

  test.each(['Wed, 21 Oct 2026 07:28:00 GMT', '2.5', '-2', '2 s', ''])('a Retry-After that isn’t a whole number of seconds (%j) is not read', async (value) => {
    const { api, times } = setup([busy(null, { 'Retry-After': value }), doneCheck()]);
    outcome(api.check({ text: 'x' }));
    await run(30);
    expect(times()).toEqual([0, 1]);
  });
});

describe('the platform’s 429 and 503, which have no Error object (B.4)', () => {
  test.each([429, 503])('a %i four times: about 1, 2 and 4 s apart, then busy', async (status) => {
    const { api, times } = setup([platform(status), platform(status), platform(status), platform(status)]);
    const check = outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 1, 3, 7]);
    expect(check).toMatchObject({ at: 7, error: { status, code: 'service_unavailable', platform: true } });
  });

  test.each([
    ['at its shortest, half', () => 0, [0, 0.5, 1.5, 3.5]],
    ['near its longest, one and a half', () => 0.998, [0, 1.498, 4.494, 10.486]],
  ])('each wait is times its own random factor: %s', async (_, random, expected) => {
    const { api, times } = setup([platform(), platform(), platform(), doneCheck()], { random });
    outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual(expected);
  });

  test('the factor is drawn for each wait', async () => {
    const factors = [0, 0.5, 0.75];
    const { api, times } = setup([platform(), platform(), platform(), doneCheck()], { random: () => factors.shift()! });
    outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 0.5, 2.5, 7.5]);
  });

  test('without a random source of its own, it is Math.random', async () => {
    vi.spyOn(Math, 'random').mockReturnValue(0.25);
    const { api, times } = setup([platform(), doneCheck()], { random: undefined });
    outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 0.75]);
  });

  test.each([
    ['text', new Response('Rate exceeded.', { status: 429 })],
    ['JSON that is no Error object', json(429, { error: { code: 429, message: 'm' } })],
    ['JSON whose code is a number', json(429, { code: 429 })],
    ['a JSON null', json(429, null)],
    ['JSON with a retry_after but no code', json(429, { retry_after: 6 })],
  ])('%s is the platform’s too', async (_, answer) => {
    const { api, times } = setup([answer, doneCheck()]);
    outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 1]);
  });

  test('its Retry-After header isn’t the service’s: the backoff stands', async () => {
    const { api, times } = setup([platform(429, { 'Retry-After': '6' }), doneCheck(), platform(503, { 'Retry-After': '6' })]);
    outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 1]);
    await expect(api.explanation('x:1')).rejects.toMatchObject({ status: 503, retryAfter: null });
  });

  test('an Error object that doesn’t say how long waits as the platform’s does, and keeps its code', async () => {
    const { api, times } = setup([limited(), limited(), limited(), limited()]);
    const check = outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 1, 3, 7]);
    expect(check.error).toMatchObject({ code: 'rate_limited', platform: false });
  });
});

describe('no answer at all', () => {
  test('a check that can’t reach the service is sent again three times, then 20d', async () => {
    const { api, times } = setup([lost(), lost(), lost(), lost()]);
    const check = outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 1, 3, 7]);
    expect(check).toMatchObject({ at: 7, error: { status: 0, code: 'network' } });
  });

  test('the answer that comes in between is the result', async () => {
    const { api, times } = setup([lost(), doneCheck()]);
    const check = outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 1]);
    expect(check.value).toEqual({ result, fromCache: false });
  });

  test('while the browser says it is offline, the reader is told at once (20d)', async () => {
    offline(true);
    const { api, sent } = setup([lost()]);
    const check = outcome(api.check({ text: 'x' }));
    await run(0);
    expect(check).toMatchObject({ at: 0, error: { code: 'network' } });
    await run(60);
    expect(sent).toHaveLength(1);
  });

  test('a connection that goes during a wait ends the retries', async () => {
    const { api, times } = setup([lost(), lost()]);
    const check = outcome(api.check({ text: 'x' }));
    await vi.advanceTimersByTimeAsync(500);
    offline(true);
    await run(60);
    expect(times()).toEqual([0, 1]);
    expect(check).toMatchObject({ at: 1, error: { code: 'network' } });
  });

  test('an answered 503 is sent again whatever the browser says of the connection', async () => {
    offline(true);
    const { api, times } = setup([busy(1), platform(), doneCheck()]);
    outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 1, 3]);
  });
});

describe('a mix of reasons', () => {
  test('three retries in all; the backoff goes by the number of the retry, and the last error is shown', async () => {
    const { api, times } = setup([busy(1), lost(), platform(), limited(1)]);
    const check = outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 1, 3, 7]);
    expect(check).toMatchObject({ at: 7, error: { code: 'rate_limited', retryAfter: 1 } });
  });

  test('the backoff’s waits are not counted in the 7 s', async () => {
    const { api, times } = setup([platform(), lost(), busy(7), doneCheck()]);
    const check = outcome(api.check({ text: 'x' }));
    await run(60);
    expect(times()).toEqual([0, 1, 3, 10]);
    expect(check.value).toEqual({ result, fromCache: false });
  });
});

describe('never sent again', () => {
  test.each([400, 401, 403, 404, 409, 422, 500, 502])('an answer of %i', async (status) => {
    const { api, sent } = setup([json(status, { code: 'invalid_request', message: 'm', retry_after: 1 }, { 'Retry-After': '1' })]);
    const vote = outcome(api.vote('x:1', 'real'));
    await run(60);
    expect(sent).toHaveLength(1);
    expect(vote).toMatchObject({ at: 0, error: { status } });
  });

  test('an answer that can’t be read', async () => {
    const { api, sent } = setup([new Response('<!doctype html>', { status: 200 })]);
    const check = outcome(api.check({ text: 'x' }));
    await run(60);
    expect(sent).toHaveLength(1);
    expect(check.error).toBeInstanceOf(SyntaxError);
  });

  test('a check that failed, which is an answer (200), whatever retry_after it names', async () => {
    const { api, sent } = setup([json(200, { check_id: 'c', post_id: 'x:1', status: 'failed', error: { code: 'service_unavailable', message: 'm', retry_after: 1 } })]);
    const check = outcome(api.check({ text: 'x' }));
    await run(60);
    expect(sent).toHaveLength(1);
    expect(check.error).toMatchObject({ status: 200, code: 'service_unavailable', retryAfter: 1 });
  });

  test('a token that can’t be had', async () => {
    const { api, sent } = setup([], { token: async () => Promise.reject(new Error('sign-in')) });
    const check = outcome(api.check({ text: 'x' }));
    await run(60);
    expect(sent).toHaveLength(0);
    expect(check).toMatchObject({ at: 0, error: new Error('sign-in') });
  });
});

describe('which requests are sent again', () => {
  const answered = () => json(200, {});

  test.each<[string, (api: Api) => Promise<unknown>]>([
    ['a check', (api) => api.check({ text: 'x' })],
    ['a vote', (api) => api.vote('x:1', 'real')],
    ['the agreement to the notice', (api) => api.recordConsent('1')],
    ['a post', (api) => api.getPost('x:1')],
    ['Needs votes', (api) => api.listNeedsVotes()],
    ['Your votes', (api) => api.listMyVotes()],
    ['the account, for its page', (api) => api.getMe({ retry: true })],
  ])('%s: after a busy answer, the platform’s, and none', async (name, call) => {
    const { api, times } = setup([busy(1), platform(), lost(), name === 'a check' ? doneCheck() : answered()]);
    const ended = outcome(call(api));
    await run(60);
    expect(times()).toEqual([0, 1, 3, 7]);
    expect(ended).toMatchObject({ at: 7 });
    expect(ended.error).toBeUndefined();
  });

  test('a poll of a running check', async () => {
    const { api, sent } = setup([running(202), busy(1), lost(), running(), doneCheck()]);
    const check = outcome(api.check({ text: 'x' }));
    await run(60);
    // The first poll at 1 s, its retries at 2 and 4 s, the next poll a second after its answer.
    expect(sent.map((s) => [s.at, s.method])).toEqual([[0, 'POST'], [1, 'GET'], [2, 'GET'], [4, 'GET'], [5, 'GET']]);
    expect(check.value).toEqual({ result, fromCache: false });
  });

  test.each<[string, (api: Api) => Promise<unknown>]>([
    ['Which words mattered', (api) => api.explanation('x:1')],
    ['the history', (api) => api.getHistory('x:1')],
    ['the account, for a vote', (api) => api.getMe()],
    ['Delete account', (api) => api.deleteMe()],
    ['Was this explanation helpful?', (api) => api.helpful('x:1', true)],
    ['Report a problem', (api) => api.report('x:1', { option: 'other' })],
    ['a read of a post that asks for one try', (api) => api.getPost('x:1', { retry: false })],
  ])('not %s: its error is there at once', async (_, call) => {
    for (const answer of [busy(1), platform(), lost()]) {
      const { api, sent } = setup([answer]);
      const ended = outcome(call(api));
      await run(60);
      expect(sent).toHaveLength(1);
      expect(ended.at).toBe(0);
      expect(ended.error).toBeInstanceOf(ApiError);
    }
  });
});

describe('a check called off (Cancel, another post, a newer check)', () => {
  /** How many abort listeners a signal holds. */
  function watched() {
    const ctl = new AbortController();
    let listeners = 0;
    const { addEventListener, removeEventListener } = ctl.signal;
    vi.spyOn(ctl.signal, 'addEventListener').mockImplementation(function (this: AbortSignal, ...args: Parameters<typeof addEventListener>) {
      listeners++;
      addEventListener.apply(ctl.signal, args);
    } as typeof addEventListener);
    vi.spyOn(ctl.signal, 'removeEventListener').mockImplementation(function (this: AbortSignal, ...args: Parameters<typeof removeEventListener>) {
      listeners--;
      removeEventListener.apply(ctl.signal, args);
    } as typeof removeEventListener);
    return { ctl, listeners: () => listeners };
  }

  test.each([
    ['for retry_after', busy(5)],
    ['after the platform’s answer', platform()],
    ['after no answer', lost()],
  ])('during a wait %s: aborted at once, and nothing more is sent', async (_, answer) => {
    const ctl = new AbortController();
    const { api, sent } = setup([answer]);
    const check = outcome(api.check({ text: 'x' }, { signal: ctl.signal }));
    await vi.advanceTimersByTimeAsync(400);
    ctl.abort();
    await run(0);
    expect(check).toMatchObject({ at: 0.4, error: { status: 0, code: 'aborted' } });
    expect(vi.getTimerCount()).toBe(0);
    await run(60);
    expect(sent).toHaveLength(1);
  });

  test('a post whose row is no longer the one wanted is not asked for again', async () => {
    const ctl = new AbortController();
    const { api, sent } = setup([busy(1)]);
    const post = outcome(api.getPost('x:1', { signal: ctl.signal }));
    await vi.advanceTimersByTimeAsync(400);
    ctl.abort();
    await run(60);
    expect(post).toMatchObject({ at: 0.4, error: { status: 0, code: 'aborted' } });
    expect(sent).toHaveLength(1);
  });

  test('while a poll’s retry waits', async () => {
    const ctl = new AbortController();
    const { api, sent } = setup([running(202), busy(5)]);
    const check = outcome(api.check({ text: 'x' }, { signal: ctl.signal }));
    await run(2);
    ctl.abort();
    await run(60);
    expect(sent).toHaveLength(2);
    expect(check).toMatchObject({ at: 2, error: { code: 'aborted' } });
  });

  test('before a wait: the answer that asks for one comes after Cancel', async () => {
    const ctl = new AbortController();
    const { api, sent } = setup([
      () => {
        ctl.abort();
        return busy(1);
      },
    ]);
    const check = outcome(api.check({ text: 'x' }, { signal: ctl.signal }));
    await run(0);
    expect(check).toMatchObject({ at: 0, error: { code: 'aborted' } });
    expect(vi.getTimerCount()).toBe(0);
    await run(60);
    expect(sent).toHaveLength(1);
  });

  test('before a poll’s wait: the running answer comes after Cancel', async () => {
    const ctl = new AbortController();
    const { api, sent } = setup([
      () => {
        ctl.abort();
        return running(202);
      },
    ]);
    const check = outcome(api.check({ text: 'x' }, { signal: ctl.signal }));
    await run(60);
    expect(sent).toHaveLength(1);
    expect(check).toMatchObject({ at: 0, error: { code: 'aborted' } });
  });

  test('while the token is read for a retry: nothing more is sent, and the next request still reports the failures', async () => {
    const ctl = new AbortController();
    let reads = 0;
    const failures: RecognitionFailures = { waiting: async () => 2, reported: async () => {} };
    const { api, sent } = setup([lost(), json(200, {})], {
      recognitionFailures: failures,
      token: async () => {
        if (++reads === 2) ctl.abort();
        return 'tok';
      },
    });
    const check = outcome(api.check({ text: 'x' }, { signal: ctl.signal }));
    await run(60);
    expect(check).toMatchObject({ at: 1, error: { code: 'aborted' } });
    expect(sent).toHaveLength(1);
    await api.getHistory('x:1');
    expect(sent.map((s) => s.failures)).toEqual(['2', '2']);
  });

  test('a wait that ended by itself leaves no listener on the signal, and one called off none either', async () => {
    const { ctl, listeners } = watched();
    const { api } = setup([busy(1), running(202), running(), doneCheck()]);
    const check = outcome(api.check({ text: 'x' }, { signal: ctl.signal }));
    await vi.advanceTimersByTimeAsync(500);
    expect(listeners()).toBe(1);
    await run(60);
    expect(check.value).toEqual({ result, fromCache: false });
    expect(listeners()).toBe(0);
  });
});

describe('each attempt', () => {
  test('reads the token again: after a sign-out in the wait, the old one is not sent', async () => {
    let user: string | null = 'old';
    const { api, sent } = setup([busy(1), doneCheck()], { token: async () => user });
    outcome(api.check({ text: 'x' }));
    await vi.advanceTimersByTimeAsync(500);
    user = null;
    await run(60);
    expect(sent.map((s) => s.auth)).toEqual(['Bearer old', null]);
  });

  test('a vote whose reader signed out in the wait is not sent again', async () => {
    let user: string | null = 'old';
    const { api, sent } = setup([busy(1)], { token: async () => user });
    const vote = outcome(api.vote('x:1', 'real'));
    await vi.advanceTimersByTimeAsync(500);
    user = null;
    await run(60);
    expect(sent).toHaveLength(1);
    expect(vote).toMatchObject({ at: 1, error: { status: 401, code: 'unauthorized' } });
  });

  function failures(start: number) {
    const source = { count: start, waiting: async () => source.count, reported: async (n: number) => void (source.count -= n) };
    return source;
  }

  test('reports the failures waiting then: an answered attempt took its own away, whatever the answer', async () => {
    const source = failures(3);
    const { api, sent } = setup([limited(1), platform(), doneCheck()], { recognitionFailures: source });
    outcome(api.check({ text: 'x' }));
    await vi.advanceTimersByTimeAsync(500);
    source.count += 1;
    await run(60);
    expect(sent.map((s) => s.failures)).toEqual(['3', '1', null]);
    expect(source.count).toBe(0);
  });

  test('an attempt without an answer took none away: the next one reports them', async () => {
    const source = failures(2);
    const { api, sent } = setup([lost(), doneCheck()], { recognitionFailures: source });
    outcome(api.check({ text: 'x' }));
    await run(60);
    expect(sent.map((s) => s.failures)).toEqual(['2', '2']);
    expect(source.count).toBe(0);
  });

  test('during a wait another request can report them, and the retry doesn’t again', async () => {
    const source = failures(2);
    const { api, sent } = setup([lost(), json(200, {}), doneCheck()], { recognitionFailures: source });
    outcome(api.check({ text: 'x' }));
    await vi.advanceTimersByTimeAsync(500);
    await api.getHistory('x:1');
    await run(60);
    expect(sent.map((s) => [s.path, s.failures])).toEqual([['/checks', '2'], ['/posts/x%3A1/history', '2'], ['/checks', null]]);
    expect(source.count).toBe(0);
  });

  test('a check called off in a wait holds no report back', async () => {
    const ctl = new AbortController();
    const { api, sent } = setup([lost(), json(200, {})], { recognitionFailures: failures(2) });
    const check = outcome(api.check({ text: 'x' }, { signal: ctl.signal }));
    await vi.advanceTimersByTimeAsync(500);
    ctl.abort();
    await run(0);
    expect(check.error).toMatchObject({ code: 'aborted' });
    await api.getHistory('x:1');
    expect(sent.map((s) => s.failures)).toEqual(['2', '2']);
  });
});

describe('how long a running check is polled (4.1.3, 4.2.2)', () => {
  test('once a second for 30 s, then busy; the 31st poll never goes out', async () => {
    const { api, times } = setup([running(202), () => running()]);
    const check = outcome(api.check({ text: 'x' }));
    await run(120);
    expect(times()).toEqual([0, ...Array.from({ length: 30 }, (_, i) => i + 1)]);
    expect(check).toMatchObject({ at: 30, error: { status: 0, code: 'service_unavailable' } });
    expect(vi.getTimerCount()).toBe(0);
  });

  test('a check that is done at 29 s is shown', async () => {
    const { api, sent } = setup([running(202), ...Array.from({ length: 28 }, () => running()), doneCheck()]);
    const check = outcome(api.check({ text: 'x' }));
    await run(120);
    expect(sent).toHaveLength(30);
    expect(check).toMatchObject({ at: 29, value: { result, fromCache: false } });
  });

  test('polls whose answers take a while: none starts after 30 s, and the check is given up at 30 s', async () => {
    const { api, times } = setup([running(202), later(400, () => running())]);
    const check = outcome(api.check({ text: 'x' }));
    await run(120);
    expect(times()).toHaveLength(1 + 21);
    expect(times().at(-1)).toBeCloseTo(29);
    expect(check).toMatchObject({ at: 30, error: { code: 'service_unavailable' } });
  });

  test.each([
    ['done: it is shown', () => doneCheck(), { value: { result, fromCache: false } }],
    ['still running: busy, at once', () => running(), { error: { code: 'service_unavailable' } }],
  ])('the poll that is out at the limit is waited for, and its answer is %s', async (_, answer, end) => {
    const { api, sent } = setup([running(202), ...Array.from({ length: 29 }, () => running()), later(5000, answer)]);
    const check = outcome(api.check({ text: 'x' }));
    await run(120);
    expect(sent).toHaveLength(31);
    expect(check).toMatchObject({ at: 35, ...end });
  });

  test('a poll’s retry wait that fits is waited out; one that would pass the limit is not', async () => {
    const polls = (n: number) => Array.from({ length: n }, () => running());
    const fits = setup([running(202), ...polls(28), busy(1), doneCheck()]);
    const first = outcome(fits.api.check({ text: 'x' }));
    await run(120);
    expect(fits.times().slice(-2)).toEqual([29, 30]);
    expect(first).toMatchObject({ at: 30, value: { result } });

    const past = setup([running(202), ...polls(27), busy(3)]);
    const second = outcome(past.api.check({ text: 'x' }));
    await run(120);
    expect(past.times().at(-1)).toBe(28);
    expect(second).toMatchObject({ at: 28, error: { code: 'service_unavailable', retryAfter: 3 } });

    const unreached = setup([running(202), ...polls(27), lost(), lost()]);
    const third = outcome(unreached.api.check({ text: 'x' }));
    await run(120);
    // At 28 s, again a second later; the next wait is 2 s.
    expect(unreached.times().slice(-2)).toEqual([28, 29]);
    expect(third).toMatchObject({ at: 29, error: { code: 'network' } });
  });

  test('it counts from the first answer that says running, so the retries of the check itself are not in it', async () => {
    const { api, times } = setup([busy(5), running(202), () => running()]);
    const check = outcome(api.check({ text: 'x' }));
    await run(120);
    expect(times().at(-1)).toBe(35);
    expect(check).toMatchObject({ at: 35, error: { code: 'service_unavailable' } });
  });

  test('a wait that comes back late, as after the computer has slept, polls no more', async () => {
    const asleep = async (ms: number) => void vi.setSystemTime(Date.now() + ms + 60_000);
    const { api, sent } = setup([running(202)], { pause: asleep });
    const check = outcome(api.check({ text: 'x' }));
    await run(0);
    expect(sent).toHaveLength(1);
    expect(check.error).toMatchObject({ code: 'service_unavailable' });

    const waits: number[] = [];
    const retried = setup([running(202), busy(1)], {
      pause: async (ms) => {
        waits.push(ms);
        vi.setSystemTime(Date.now() + ms + (waits.length === 2 ? 60_000 : 0));
      },
    });
    const second = outcome(retried.api.check({ text: 'x' }));
    await run(0);
    expect(retried.sent).toHaveLength(2);
    expect(second.error).toMatchObject({ code: 'service_unavailable', retryAfter: 1 });
  });

  test('pollLimitMs changes it', async () => {
    const { api, sent } = setup([running(202), () => running()], { pollLimitMs: 5000 });
    const check = outcome(api.check({ text: 'x' }));
    await run(120);
    expect(sent).toHaveLength(6);
    expect(check).toMatchObject({ at: 5, error: { code: 'service_unavailable' } });
  });

  test('Cancel ends it at once', async () => {
    const ctl = new AbortController();
    const { api, sent } = setup([running(202), () => running()]);
    const check = outcome(api.check({ text: 'x' }, { signal: ctl.signal }));
    await vi.advanceTimersByTimeAsync(3500);
    ctl.abort();
    await run(120);
    expect(sent).toHaveLength(4);
    expect(check).toMatchObject({ at: 3.5, error: { code: 'aborted' } });
  });
});
