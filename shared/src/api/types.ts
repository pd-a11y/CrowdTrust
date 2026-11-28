import type { components } from './schema';

type S = components['schemas'];
export type PostId = S['PostId'];
export type CheckRequest = S['CheckRequest'];
export type Check = S['Check'];
export type Progress = S['Progress'];
export type Post = S['Post'];
export type Band = S['Score']['band'];
export type Reasons = S['Reasons'];
export type ReasonItem = S['ReasonItem'];
export type Machine = S['Machine'];
export type FactCheck = S['FactCheck'];
export type Crowd = S['Crowd'];
export type Vote = S['VoteRequest']['vote'];
export type User = S['User'];
export type VoteList = S['VoteList'];
export type NeedsVotesList = S['NeedsVotesList'];
export type HelpfulRequest = S['HelpfulRequest'];
export type ReportRequest = S['ReportRequest'];
export type UnreadableReason = NonNullable<S['Error']['reason']>;

/*
 * Ahead of the contract: system design 4.1.3 and appendix B (Chapter 4, revised 26 Nov 2026). Contract v1.4 doesn't
 * carry these values yet; the panel reads them when they are present, and docs/api/openapi.yaml, the generated schema
 * and the backend change in their own pull request (NFR-MT-1).
 * - `score.blended_band` (B.1): the band of `blended_index`, as in “Without the fact-check, it would be 21 (Fake).” (07)
 * - the error code `check_failed` (B.2, HTTP 422): three failed checks of one post under one model version (20c)
 * - the history cause `correction` (B.8): a wrongly matched fact-check corrected
 * - `GET /posts/{post_id}/explanation` (B.6): Which words mattered (16e to 16h), no sign-in; `api.explanation`
 *   asks it, and the mock serves it
 * - `reasons_status` is gone: reasons are computed with the score. v1.4 still requires it, so the fixtures send `ready`;
 *   nothing reads it.
 */
export type Score = S['Score'] & { blended_band?: Band };
export type Result = Omit<S['Result'], 'score'> & { score: Score | null };
export type VoteResult = Omit<S['VoteResult'], 'score'> & { score: Score };
export type HistoryCause = S['HistoryEntry']['cause'] | 'correction';
export type HistoryEntry = Omit<S['HistoryEntry'], 'cause'> & { cause: HistoryCause };
export type History = Omit<S['History'], 'entries'> & { entries: HistoryEntry[] };
export type ApiErrorBody = Omit<S['Error'], 'code'> & { code: S['Error']['code'] | 'check_failed' };

/** B.6: one word of the post's text, the side it pushes the content score towards and its weight relative to the largest, 0 to 1. */
export interface ExplanationWord {
  word: string;
  direction: 'real' | 'fake';
  weight: number;
}

/** B.6: `ready` with at most 10 words; `unavailable` when the post was scored by another model version. */
export interface Explanation {
  status: 'ready' | 'unavailable';
  words: ExplanationWord[];
  model_version: string;
  text_sha256: string;
}
