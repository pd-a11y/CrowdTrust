// Was this explanation helpful? (FR-CL-7) and Report a problem (FR-CL-8): where the answers go.
// Their API routes are settled with the v1.3 contract (system design, 4.1.3). Until then each host keeps them on the
// device: a thumb stays pressed on the next visit, a second choice replaces the first, and reports wait to be sent.

export type Problem = 'fact_check' | 'link' | 'other';

export interface ProblemReport {
  problem: Problem;
  details: string;
}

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
