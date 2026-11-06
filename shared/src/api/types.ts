import type { components } from './schema';

type S = components['schemas'];
export type PostId = S['PostId'];
export type CheckRequest = S['CheckRequest'];
export type Check = S['Check'];
export type Progress = S['Progress'];
export type Result = S['Result'];
export type Post = S['Post'];
export type Score = S['Score'];
export type Band = S['Score']['band'];
export type Reasons = S['Reasons'];
export type ReasonItem = S['ReasonItem'];
export type Machine = S['Machine'];
export type FactCheck = S['FactCheck'];
export type Crowd = S['Crowd'];
export type History = S['History'];
export type HistoryEntry = S['HistoryEntry'];
export type Vote = S['VoteRequest']['vote'];
export type VoteResult = S['VoteResult'];
export type User = S['User'];
export type VoteList = S['VoteList'];
export type NeedsVotesList = S['NeedsVotesList'];
export type HelpfulRequest = S['HelpfulRequest'];
export type ReportRequest = S['ReportRequest'];
export type ApiErrorBody = S['Error'];
/** API v1.3 (system design 4.2.3): degradation is expressed in the API. */
export type ReasonsStatus = S['Result']['reasons_status'];
export type UnreadableReason = NonNullable<ApiErrorBody['reason']>;
