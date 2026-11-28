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
  ) {
    super(code);
    this.name = 'ApiError';
  }
}

/**
 * A 429 or 503 without an Error object comes from the hosting platform, not from CrowdTrust (no instance was free), so it
 * is `service_unavailable`, not `rate_limited` (system design, appendix B.4).
 */
export async function errorFrom(res: Response): Promise<ApiError> {
  const body = (await res.json().catch(() => null)) as Partial<ApiErrorBody> | null;
  const code = body?.code ?? (res.status === 401 ? 'unauthorized' : res.status === 404 ? 'not_found' : 'service_unavailable');
  return new ApiError(res.status, code, body?.reason ?? null, body?.retry_after ?? null);
}
