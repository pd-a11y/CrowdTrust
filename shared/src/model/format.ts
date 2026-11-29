// Copy rules from the UI package README (Sample data: Rules the samples follow).
import type { Band, Crowd, Score } from '../api/types';
import { isBand, lookup } from './known';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export interface DateParts {
  iso: string;
  text: string;
}

/** "12 Oct 2026" in the reader's time zone; date-only values are taken as written. */
export function day(value: string): DateParts {
  const only = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  const d = only ? new Date(Number(only[1]), Number(only[2]) - 1, Number(only[3])) : new Date(value);
  const y = d.getFullYear();
  const m = d.getMonth();
  const dd = d.getDate();
  return { iso: `${y}-${String(m + 1).padStart(2, '0')}-${String(dd).padStart(2, '0')}`, text: `${dd} ${MONTHS[m]} ${y}` };
}

/** "−6", "+4", "0" (U+2212 minus). */
export const signed = (n: number) => (n > 0 ? `+${n}` : n < 0 ? `−${-n}` : '0');

export const bandWord: Record<Band, string> = { fake: 'Fake', uncertain: 'Uncertain', real: 'Real' };

/** The line under the number without a fact-check: the band's definition, as How it works gives it (Pass 7.6). */
export const bandLine: Record<Band, string> = {
  fake: 'The evidence points to the claim being false.',
  uncertain: 'The evidence doesn’t point clearly either way yet.',
  real: 'The evidence points to the claim being true.',
};

/**
 * The score without its fact-check takes its band word (Pass 7.8: one set of words): "21 (Fake)." in "Without the
 * fact-check, it would be 21 (Fake)." A missing or unknown `blended_band` is left out: "21." (README, 20d and 20e).
 */
export const withoutFactCheck = (score: Pick<Score, 'blended_index'> & Partial<Pick<Score, 'blended_band'>>): string =>
  isBand(score.blended_band) ? `${score.blended_index} (${bandWord[score.blended_band]}).` : `${score.blended_index}.`;

/** The muted note under the band's definition while no one has voted (FR-MS-3), rounded to the nearest 10. */
export function calibrationNote(score: number): string {
  const near = Math.round(score / 10) * 10;
  if (near === 0) return 'Fewer than 1 in 10 posts scored under 5 turned out true.';
  if (near === 100) return 'More than 9 in 10 posts scored over 95 turned out true.';
  const share = near === 50 ? 'About half of posts' : `About ${near / 10} in 10 posts`;
  return `${share} scored near ${near} turned out true.`;
}

/** Bar width in px: 4 px a point, scaled so the longest bar is at most 40 px. */
export function barWidth(effect: number, largest: number): number {
  const scale = largest > 10 ? 40 / largest : 4;
  return Math.round(Math.abs(effect) * scale);
}

export const percent = (share: number) => `${Math.round(share * 100)}%`;

/** "7% weight: 90% Real from about 3 weighted votes." */
export function votersSentence(crowd: Crowd): string | null {
  if (crowd.weight === null || crowd.real_share === null || crowd.n_eff === null) return null;
  const real = crowd.real_share >= 50;
  const side = `${Math.round(real ? crowd.real_share : 100 - crowd.real_share)}% ${real ? 'Real' : 'Fake'}`;
  return `${percent(crowd.weight)} weight: ${side} from about ${Math.round(crowd.n_eff)} weighted votes.`;
}

/** Before you vote, Voters gives its level: "low weight", "medium weight" or "high weight"; null for a level this version doesn't know. */
export const weightLevel = (crowd: Crowd): string | null => lookup({ low: 'low weight', medium: 'medium weight', high: 'high weight' }, crowd.weight_level);

/**
 * A cause in Score history (18). A correction (system design 4.2.5) takes a fact-check that was matched to the wrong post
 * off it; the design has no frame for it yet, and it reads "Fact-check removed", beside "Fact-check published". A cause
 * this version doesn't know is left out, and the entry reads without it.
 */
export const causeLabel = (cause: string): string | null =>
  lookup({ first_check: 'First checked', votes: 'Voters', fact_check: 'Fact-check published', correction: 'Fact-check removed' }, cause);

/**
 * The cause in 13's line, "Changed from 51 on 14 Oct 2026: fact-check published." (the handover copy: fact-check
 * published, or voters); after a correction, "Changed from 10 on 14 Oct 2026: fact-check removed."
 */
export const changeCause = (cause: string): string | null =>
  lookup({ first_check: 'first checked', votes: 'voters', fact_check: 'fact-check published', correction: 'fact-check removed' }, cause);
