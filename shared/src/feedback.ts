// Was this explanation helpful? (FR-CL-7) and Report a problem (FR-CL-8): where the answers go.
// `apiFeedback` sends them to the API (v1.5, `POST /posts/{id}/feedback` and `/reports`), which keeps no account or IP
// (NFR-PR-1); the reader's own helpful answer is also kept on the device, so the thumb stays pressed on the next visit
// and a second choice replaces the first. `localFeedback` is the device-only implementation, for a host without the API.

import type { Api } from './api/client';
import type { ReportRequest } from './api/types';

export type Problem = ReportRequest['option'];

export type ProblemReport = ReportRequest;

/** The longest note the API takes with a report (`ReportRequest.note`); the sheet's box stops there. */
export const NOTE_MAX = 500;

export interface Feedback {
  /** The answer kept for a post, or null. */
  helpful(postId: string): Promise<boolean | null>;
  rate(postId: string, helpful: boolean): Promise<void>;
  report(postId: string, report: ProblemReport): Promise<void>;
}

/** A key-value store: `localStorage` on the website, `chrome.storage.local` in the extension. */
export interface KeyValue {
  get(key: string): Promise<unknown>;
  set(key: string, value: unknown): Promise<void>;
}

export const HELPFUL_PREFIX = 'helpful:';
export const REPORTS_KEY = 'reports';
const MAX_REPORTS = 50;

export function localFeedback(store: KeyValue): Feedback {
  return {
    async helpful(postId) {
      const value = await store.get(HELPFUL_PREFIX + postId);
      return typeof value === 'boolean' ? value : null;
    },
    rate: (postId, helpful) => store.set(HELPFUL_PREFIX + postId, helpful),
    async report(postId, report) {
      const kept = await store.get(REPORTS_KEY);
      const list = Array.isArray(kept) ? (kept as unknown[]) : [];
      await store.set(REPORTS_KEY, [...list, { post_id: postId, ...report, at: new Date().toISOString() }].slice(-MAX_REPORTS));
    },
  };
}

export function apiFeedback(api: Pick<Api, 'helpful' | 'report'>, store: KeyValue): Feedback {
  const own = localFeedback(store);
  return {
    helpful: (postId) => own.helpful(postId),
    async rate(postId, helpful) {
      await own.rate(postId, helpful);
      await api.helpful(postId, helpful).catch(() => undefined);
    },
    report: (postId, report) => api.report(postId, report),
  };
}

/** `localStorage` or `sessionStorage` as a key-value store, with JSON values. */
export function webStorage(storage: Storage): KeyValue {
  return {
    get: async (key) => {
      const raw = storage.getItem(key);
      return raw === null ? undefined : (JSON.parse(raw) as unknown);
    },
    set: async (key, value) => storage.setItem(key, JSON.stringify(value)),
  };
}
