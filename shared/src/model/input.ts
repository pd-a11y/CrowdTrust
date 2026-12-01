import type { CheckRequest } from '../api/types';

export const MAX_TEXT = 5000;
const X_POST = /^https?:\/\/(?:www\.|mobile\.)?(?:x|twitter)\.com\/[A-Za-z0-9_]+\/status\/(\d+)/i;

export const isXPost = (value: string) => X_POST.test(value.trim());

/** The status number of a link to a post on X, or null for anything else. */
const statusOf = (value: string) => X_POST.exec(value.trim())?.[1] ?? null;

/** A single link is sent as `url` (non-X links get `unsupported_link`); anything else as `text`. */
export function toRequest(input: string): CheckRequest | null {
  const value = input.trim();
  if (!value) return null;
  if (/^https?:\/\/\S+$/i.test(value)) return { url: value };
  return { text: value };
}

/** The post a request names: the status of its X link, however the link is written, else the link itself, else the text. */
function postOf({ url, text }: CheckRequest): string {
  const status = url === undefined ? null : statusOf(url);
  if (status !== null) return `x:${status}`;
  return url === undefined ? `text:${text?.trim() ?? ''}` : `url:${url.trim()}`;
}

/** The same post, checked the same way (B.5). The page text a client sends with a link doesn't make it another post. */
export const sameSubmission = (a: CheckRequest, b: CheckRequest): boolean => postOf(a) === postOf(b) && (a.override_gate ?? false) === (b.override_gate ?? false);
