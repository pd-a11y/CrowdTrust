import type { ApiErrorBody, UnreadableReason } from './types';

/**
 * Client-side only: `network`, no response arrived (20d); `aborted`, Cancel; `unknown`, an answer this version doesn't
 * know, such as a check status it has no screen for (20e).
 */
export type ErrorCode = ApiErrorBody['code'] | 'network' | 'aborted' | 'unknown';

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: ErrorCode,
    readonly reason: UnreadableReason | null = null,
    readonly retryAfter: number | null = null,
    /** The hosting platform's answer, which carries no Error object (appendix B.4). */
    readonly platform = false,
  ) {
    super(code);
    this.name = 'ApiError';
  }
}

/** Retry-After as the service sends it, a whole number of seconds; an HTTP date is not read. */
function headerSeconds(res: Response): number | null {
  const value = res.headers.get('Retry-After')?.trim() ?? '';
  return /^\d+$/.test(value) ? Number(value) : null;
}

/**
 * A 429 or 503 without an Error object comes from the hosting platform, not from CrowdTrust (no instance was free), so it
 * is `service_unavailable`, not `rate_limited` (system design, appendix B.4). `retry_after` is the Error object's, else
 * the Retry-After header's that came with it.
 */
export async function errorFrom(res: Response): Promise<ApiError> {
  const body = (await res.json().catch(() => null)) as Partial<ApiErrorBody> | null;
  const platform = typeof body?.code !== 'string';
  const code = (platform ? null : body?.code) ?? (res.status === 401 ? 'unauthorized' : res.status === 404 ? 'not_found' : 'service_unavailable');
  return new ApiError(res.status, code, body?.reason ?? null, body?.retry_after ?? (platform ? null : headerSeconds(res)), platform);
}
