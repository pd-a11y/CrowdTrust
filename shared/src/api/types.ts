import type { components } from './schema';

type S = components['schemas'];
export type PostId = S['PostId'];
export type CheckRequest = S['CheckRequest'];
export type Check = S['Check'];
export type Progress = S['Progress'];
export type Post = S['Post'];
export type Score = S['Score'];
export type Band = S['Score']['band'];
export type Reasons = S['Reasons'];
export type ReasonItem = S['ReasonItem'];
export type Machine = S['Machine'];
export type Crowd = S['Crowd'];
export type History = S['History'];
export type HistoryEntry = S['HistoryEntry'];
export type Vote = S['VoteRequest']['vote'];
export type VoteResult = S['VoteResult'];
export type User = S['User'];
export type VoteList = S['VoteList'];
export type NeedsVotesList = S['NeedsVotesList'];
export type ApiErrorBody = S['Error'];

/*
 * API v1.3 (system design, chapter 4, table 4.5) adds three values that the Pass 7.6 screens show. The panel reads them
 * when they are present; they are typed here until docs/api/openapi.yaml carries them, which happens in the contract's
 * own pull request (NFR-MT-1): `reasons_status` (09b, 09c), `fact_check.searched` (12b) and the `unavailable` reason of
 * `post_unreadable` (04b).
 */
export type ReasonsStatus = 'ready' | 'pending' | 'unavailable';
export type FactCheck = S['FactCheck'] & { searched?: boolean };
export type Result = Omit<S['Result'], 'fact_check'> & { fact_check: FactCheck | null; reasons_status?: ReasonsStatus };
export type UnreadableReason = NonNullable<ApiErrorBody['reason']> | 'unavailable';
