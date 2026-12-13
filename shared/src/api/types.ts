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
/** 4.1.6.8: how many of the account's own votes a published fact-check settled each way. */
export type PrivateRecord = S['PrivateRecord'];
export type VoteList = S['VoteList'];
/** 4.1.6.8: how one vote of Your votes stands with a published fact-check. */
export type Settlement = S['VoteRecord']['settlement'];
export type NeedsVotesList = S['NeedsVotesList'];
export type FeedbackRequest = S['FeedbackRequest'];
export type ConsentRequest = S['ConsentRequest'];
export type ReportRequest = S['ReportRequest'];
export type UnreadableReason = NonNullable<S['Error']['reason']>;
export type Score = S['Score'];
export type Result = S['Result'];
export type VoteResult = S['VoteResult'];
export type HistoryCause = S['HistoryEntry']['cause'];
export type HistoryEntry = S['HistoryEntry'];
export type History = S['History'];
export type ApiErrorBody = S['Error'];
/** B.6: one word of the post's text, the side it pushes the content score towards and its weight relative to the largest, 0 to 1. */
export type ExplanationWord = S['ExplanationWord'];
/** B.6: `ready` with at most 10 words; `unavailable` when the post was scored by another model version. */
export type Explanation = S['Explanation'];
