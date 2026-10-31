import type { CheckRequest } from '../api/types';

export const MAX_TEXT = 5000;
const X_POST = /^https?:\/\/(?:www\.|mobile\.)?(?:x|twitter)\.com\/[A-Za-z0-9_]+\/status\/\d+/i;

export const isXPost = (value: string) => X_POST.test(value.trim());

/** A single link is sent as `url` (non-X links get `unsupported_link`); anything else as `text`. */
export function toRequest(input: string): CheckRequest | null {
  const value = input.trim();
  if (!value) return null;
  if (/^https?:\/\/\S+$/i.test(value)) return { url: value };
  return { text: value };
}
