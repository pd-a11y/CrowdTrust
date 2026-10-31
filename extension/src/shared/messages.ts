import type { Band } from '@shared/api/types';

/** What the content script read from the post (display only; the server reads the post itself, D3). */
export interface PagePost {
  url: string;
  page_text: string | null;
  handle: string | null;
  date: string | null;
}

export interface PendingCheck {
  tabId: number;
  post: PagePost;
  at: number;
}

export type Message =
  | { type: 'ct:read-post'; at: 'pointer' | 'page' }
  | { type: 'ct:band'; tabId: number; band: Band | null; score: number | null };

export const PENDING_KEY = 'pendingCheck';
