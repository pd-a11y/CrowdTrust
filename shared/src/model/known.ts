// What this version knows of the API's values (UI package README, notes on 20d and 20e; system design, table 4.5, the
// row for unknown values). A value a result can't be drawn without, such as a band, a basis or a gate status this
// version doesn't know, gives 20e; an unknown detail, such as a weight level or a cause in the history, is left out and
// its line reads without it. Unknown values never break a result.
import type { Band, Result } from '../api/types';

const BANDS: readonly string[] = ['fake', 'uncertain', 'real'];
const BASES: readonly string[] = ['fact_check', 'blended'];
const GATES: readonly string[] = ['pass', 'no_claim', 'not_english'];

export const isBand = (value: unknown): value is Band => typeof value === 'string' && BANDS.includes(value);

/** The words for `key`, or null when this version has none (a key from the network is never looked up on the prototype). */
export function lookup(words: Record<string, string>, key: unknown): string | null {
  return typeof key === 'string' && Object.hasOwn(words, key) ? words[key]! : null;
}

/**
 * Whether a result can be drawn: its band, basis and gate status are values this version knows, and a scored result has
 * the parts every result screen draws. Otherwise the panel shows 20e, This version can’t show the answer.
 */
export function drawable(result: Result | null | undefined): boolean {
  if (!result || typeof result !== 'object' || !result.post || !result.gate || !GATES.includes(result.gate.status)) return false;
  const { score } = result;
  if (!score) return result.gate.status !== 'pass';
  return isBand(score.band) && BASES.includes(score.basis) && !!result.machine && !!result.fact_check && !!result.crowd;
}
