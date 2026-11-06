import type { ApiErrorBody, UnreadableReason } from './types';

// `network` is client-side only: no response arrived.
export type ErrorCode = ApiErrorBody['code'] | 'network' | 'aborted';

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

export async function errorFrom(res: Response): Promise<ApiError> {
  const body = (await res.json().catch(() => null)) as (Partial<ApiErrorBody> & { reason?: UnreadableReason | null }) | null;
  const code = body?.code ?? (res.status === 401 ? 'unauthorized' : res.status === 404 ? 'not_found' : res.status === 429 ? 'rate_limited' : 'service_unavailable');
  return new ApiError(res.status, code, body?.reason ?? null, body?.retry_after ?? null);
}
