// Which words mattered: what this version takes from the service's answer (system design, appendix B.6 and
// table 4.5) and how the package shows it (UI package README, Sample data: Rules the samples follow). Unknown values
// never break the section: a word this version can't show is left out, and an answer with none to show reads as one
// with no word details.
import type { ExplanationWord } from '../api/types';

/** At most five words a group, largest first (the package's placeholder; B.11: at most 10, at most 5 in each group). */
export const GROUP_SIZE = 5;

export type Direction = ExplanationWord['direction'];

/** A word this version can show: text, a direction it knows (real or fake) and a weight that is a number. */
export function knownWord(value: unknown): value is ExplanationWord {
  if (!value || typeof value !== 'object') return false;
  const w = value as Partial<ExplanationWord>;
  return typeof w.word === 'string' && w.word.trim() !== '' && (w.direction === 'real' || w.direction === 'fake') && typeof w.weight === 'number' && Number.isFinite(w.weight);
}

/**
 * The words of an answer that this version can show, or null when there are none: the status is `unavailable`, or one
 * this version doesn't know, or a `ready` answer holds no word it can show. Each null gives 16g's line.
 */
export function readyWords(answer: unknown): ExplanationWord[] | null {
  if (!answer || typeof answer !== 'object') return null;
  const { status, words } = answer as { status?: unknown; words?: unknown };
  if (status !== 'ready' || !Array.isArray(words)) return null;
  const known = words.filter(knownWord);
  return known.length ? known : null;
}

/** One group of 16f: the words that push the content score towards `direction`, largest first, at most five. */
export function group(words: readonly ExplanationWord[], direction: Direction): ExplanationWord[] {
  return words
    .filter((w) => w.direction === direction)
    .sort((a, b) => b.weight - a.weight)
    .slice(0, GROUP_SIZE);
}

/**
 * A bar's length in percent of its 120 px column, which is a weight of 1: 0.76 is 76%, 91 px. The weight is the word's
 * relative size, from 0 to 1, never a number of points; the style keeps the shortest bar at 2 px.
 */
export const barPercent = (weight: number): number => Math.round(Math.min(Math.max(weight, 0), 1) * 100);
