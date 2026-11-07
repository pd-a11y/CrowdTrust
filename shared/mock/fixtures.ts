// Sample data from the UI package README, one timeline per post.
import type { Crowd, FactCheck, History, HistoryEntry, NeedsVotesList, Post, Result, User, VoteList, VoteResult } from '../src/api/types.ts';
import { ARTICLE } from './article.ts';

const TX = 'https://sepolia.etherscan.io/tx/0x5a1e0c7d3f2b9e8a4c6d1f0b7e2a9c3d5f8b1e4a7c0d2f6b9e3a8c1d4f7b0e2a';
const TX_HASH = '0x5a1e0c7d3f2b9e8a4c6d1f0b7e2a9c3d5f8b1e4a7c0d2f6b9e3a8c1d4f7b0e2a';
const BUSES = 'From next month all city buses will be free on weekends, the council confirmed today.';

export const ids = {
  b: 'x:1845000000000000000',
  a: 'x:1845000000000000001',
  c: 'x:1845000000000000002',
  d: 'x:1845000000000000003',
  pasted: 'text:8ded1465c12100db2b83f79d4ba9920a67b0d6eedc6f6756aa5bc763de73fb1f',
} as const;

export const urls = {
  b: 'https://x.com/sample_city_news/status/1845000000000000000',
  a: 'https://x.com/sample_health_tips/status/1845000000000000001',
  c: 'https://x.com/sample_reader/status/1845000000000000002',
  d: 'https://x.com/sample_ferry_news/status/1845000000000000003',
  unreadable: 'https://x.com/sample_city_news/status/1845123456789012345',
  /** Sample D's link, pasted while X wasn't responding (04b). */
  unavailable: 'https://x.com/sample_ferry_news/status/1845567890123456789',
} as const;

export const texts = { buses: BUSES, article: ARTICLE } as const;

const post = (id: string, url: string, handle: string, day: string, text: string): Post => ({
  post_id: id,
  source: 'x',
  read_via: 'oembed',
  url,
  author_handle: handle,
  posted_at: `${day}T08:30:00Z`,
  first_checked_at: `${day}T12:00:00Z`,
  text,
});

const posts = {
  b: post(ids.b, urls.b, 'sample_city_news', '2026-10-12', BUSES),
  a: post(ids.a, urls.a, 'sample_health_tips', '2026-10-12', 'Drinking warm lemon water every morning cures type 2 diabetes. Doctors won’t tell you this.'),
  c: post(ids.c, urls.c, 'sample_reader', '2026-10-13', 'Finally finished my thesis draft. Celebrating with teh tarik tonight!'),
  d: post(ids.d, urls.d, 'sample_ferry_news', '2026-10-13', 'The harbour ferry will run every 15 minutes from Monday, the operator says.'),
  pasted: {
    post_id: ids.pasted,
    source: 'text',
    read_via: 'pasted',
    url: null,
    author_handle: null,
    posted_at: null,
    first_checked_at: '2026-10-13T12:00:00Z',
    text: BUSES,
  } satisfies Post,
};

const gatePass = { status: 'pass', reason: null, overridden: false } as const;

const noFactCheck = (recheckUntil: string, searchedAt: string): FactCheck => ({
  found: false,
  applies: false,
  stance: null,
  claim_text: null,
  claimant: null,
  rating_text: null,
  mapped_score: null,
  publisher_name: null,
  publisher_site: null,
  review_url: null,
  review_date: null,
  next_recheck_at: '2026-10-14T12:00:00Z',
  recheck_until: recheckUntil,
  searched: true,
  last_searched_at: searchedAt,
});

const appliedFalse = (claim: string, reviewDate: string, url: string, claimant: string, searchedAt: string): FactCheck => ({
  found: true,
  applies: true,
  stance: 'supports',
  claim_text: claim,
  claimant,
  rating_text: 'False',
  mapped_score: 10,
  publisher_name: 'Sample Fact Desk',
  publisher_site: 'factdesk.example',
  review_url: url,
  review_date: reviewDate,
  next_recheck_at: null,
  recheck_until: null,
  searched: true,
  last_searched_at: searchedAt,
});

const hidden = (level: Crowd['weight_level'], reason: Crowd['low_weight_reason'], signedIn: boolean): Crowd => ({
  weight_level: level,
  low_weight_reason: reason,
  weight: null,
  real_share: null,
  n_eff: null,
  real_votes: null,
  fake_votes: null,
  user_vote: null,
  can_vote: signedIn,
  cannot_vote_reason: signedIn ? null : 'signed_out',
});

const score = (trust: number, band: 'fake' | 'uncertain' | 'real', blended: number, day: string) => ({
  trust_index: trust,
  band,
  basis: trust === blended ? ('blended' as const) : ('fact_check' as const),
  blended_index: blended,
  updated_at: `${day}T12:00:00Z`,
  model_version: '4i4o-2026-10',
});

const bSource = { factor: 'source', effect: -6, label: 'Fact-checkers rated 1 of the author’s posts true and 2 false.' } as const;
const bContent = { factor: 'content', effect: 4, label: 'The wording reads slightly more like posts that turned out true.' } as const;
const bCrowd = { factor: 'crowd', effect: 3, label: 'Most weighted votes say Real.' } as const;
const bMachine = {
  m: 48,
  c: 54,
  s: 41,
  author: { handle: 'sample_city_news', reputation: 0.4, true_count: 1, false_count: 2 },
  website_rating: null,
};

const bVoted: Crowd = {
  weight_level: 'low',
  low_weight_reason: 'few_votes',
  weight: 0.07,
  real_share: 90,
  n_eff: 3.2,
  real_votes: 4,
  fake_votes: 0,
  user_vote: 'real',
  can_vote: false,
  cannot_vote_reason: 'already_voted',
};

/** Sample B, 12 Oct: first checked, no votes (09, 03, 06). */
export const b12 = (signedIn = false): Result => ({
  post: posts.b,
  gate: gatePass,
  score: score(48, 'uncertain', 48, '2026-10-12'),
  reasons: { baseline: 50, items: [bSource, bContent] },
  machine: bMachine,
  fact_check: noFactCheck('2026-11-11', '2026-10-12T12:00:00Z'),
  crowd: hidden('low', 'no_votes', signedIn),
  reasons_status: 'ready',
});

/** Sample B, 12 Oct: the score came back before its reasons (09b), or without them (09c). */
export const b12Pending = (signedIn = false): Result => ({ ...b12(signedIn), reasons: null, reasons_status: 'pending' });
export const b12Unavailable = (signedIn = false): Result => ({ ...b12(signedIn), reasons: null, reasons_status: 'unavailable' });

/** Sample B, 13 Oct, before this user votes (12, 14–15, 17, 21). */
export const b13 = (signedIn = false): Result => ({
  ...b12(signedIn),
  score: score(51, 'uncertain', 51, '2026-10-13'),
  crowd: hidden('low', 'few_votes', signedIn),
});

/** Sample B, 13 Oct, signed in, after the search for fact-checks timed out (12b). */
export const b13NotSearched = (signedIn = true): Result => ({
  ...b13(signedIn),
  fact_check: { ...noFactCheck('2026-11-11', '2026-10-13T12:00:00Z'), searched: false, last_searched_at: null },
});

/** Sample B, 13 Oct, with a related fact-check that doesn't apply (08). */
export const b13Related = (): Result => ({
  ...b13(),
  fact_check: {
    ...noFactCheck('2026-11-11', '2026-10-13T12:00:00Z'),
    found: true,
    stance: 'unclear',
    claim_text: 'City buses will be free for students from November',
    claimant: 'sample_student_news',
    rating_text: 'Mostly false',
    mapped_score: 25,
    publisher_name: 'Sample Fact Desk',
    publisher_site: 'factdesk.example',
    review_url: 'https://factdesk.example/checks/student-buses',
    review_date: '2026-10-03',
  },
});

/** Sample B, 13 Oct, after voting Real (16, 16d). */
export const b13Voted = (): VoteResult => ({
  post_id: ids.b,
  vote: 'real',
  score: score(51, 'uncertain', 51, '2026-10-13'),
  reasons: { baseline: 50, items: [bSource, bContent, bCrowd] },
  crowd: bVoted,
});

/** Sample B, 14 Oct: the fact-check rated it False (13, 18). */
export const b14 = (): Result => ({
  post: posts.b,
  gate: gatePass,
  score: score(10, 'fake', 51, '2026-10-14'),
  reasons: { baseline: 50, items: [bSource, bContent, bCrowd] },
  machine: bMachine,
  fact_check: appliedFalse('The council is making all city buses free on weekends from November', '2026-10-14', 'https://factdesk.example/checks/city-buses', 'sample_city_news', '2026-10-14T12:00:00Z'),
  crowd: { ...bVoted, cannot_vote_reason: 'verdict_published' },
  reasons_status: 'ready',
});

/** Sample A, after the 13 Oct recheck (07, 07d, 25d, 25e). */
export const a13 = (): Result => ({
  post: posts.a,
  gate: gatePass,
  score: score(10, 'fake', 21, '2026-10-13'),
  reasons: {
    baseline: 50,
    items: [
      { factor: 'source', effect: -14, label: 'Fact-checkers rated 4 of the author’s posts false and none true.' },
      { factor: 'content', effect: -12, label: 'The wording reads like posts that turned out false.' },
      { factor: 'crowd', effect: -3, label: 'Most weighted votes say Fake.' },
    ],
  },
  machine: { m: 24, c: 31, s: 16, author: { handle: 'sample_health_tips', reputation: 0.17, true_count: 0, false_count: 4 }, website_rating: null },
  fact_check: appliedFalse('Lemon water cures diabetes', '2026-09-28', 'https://factdesk.example/checks/lemon-water', 'sample_health_tips', '2026-10-13T12:00:00Z'),
  crowd: {
    weight_level: 'medium',
    low_weight_reason: null,
    weight: 0.2,
    real_share: 10,
    n_eff: 10.2,
    real_votes: 1,
    fake_votes: 11,
    user_vote: null,
    can_vote: false,
    cannot_vote_reason: 'verdict_published',
  },
  reasons_status: 'ready',
});

/** Sample C: no checkable claim (05). */
export const c13 = (): Result => ({
  post: posts.c,
  gate: { status: 'no_claim', reason: 'This looks like a personal update.', overridden: false },
  score: null,
  reasons: null,
  machine: null,
  fact_check: null,
  crowd: null,
  reasons_status: 'ready',
});

/** Sample C after Check anyway (05b). */
export const c13Anyway = (): Result => ({
  post: posts.c,
  gate: { status: 'no_claim', reason: 'This looks like a personal update.', overridden: true },
  score: score(52, 'uncertain', 52, '2026-10-13'),
  reasons: {
    baseline: 50,
    items: [
      { factor: 'source', effect: 0, label: 'Fact-checkers have not rated the author’s posts yet.' },
      { factor: 'content', effect: 2, label: 'The wording reads slightly more like posts that turned out true.' },
    ],
  },
  machine: { m: 52, c: 52, s: 50, author: { handle: 'sample_reader', reputation: 0.5, true_count: 0, false_count: 0 }, website_rating: null },
  fact_check: noFactCheck('2026-11-12', '2026-10-13T12:00:00Z'),
  crowd: hidden('low', 'no_votes', false),
  reasons_status: 'ready',
});

/** Sample D: voters at medium weight, before you vote (10). */
export const d13 = (): Result => ({
  post: posts.d,
  gate: gatePass,
  score: score(57, 'uncertain', 57, '2026-10-13'),
  reasons: {
    baseline: 50,
    items: [
      { factor: 'source', effect: 3, label: 'Fact-checkers rated 2 of the author’s posts true and none false.' },
      { factor: 'content', effect: -2, label: 'The wording reads slightly more like posts that turned out false.' },
    ],
  },
  machine: { m: 51, c: 47, s: 56, author: { handle: 'sample_ferry_news', reputation: 0.75, true_count: 2, false_count: 0 }, website_rating: null },
  fact_check: noFactCheck('2026-11-12', '2026-10-13T12:00:00Z'),
  crowd: hidden('medium', null, false),
  reasons_status: 'ready',
});

/** Sample D earlier on 13 Oct, while its voters were divided, before you vote (10b). */
export const d13Split = (): Result => ({
  ...d13(),
  score: score(51, 'uncertain', 51, '2026-10-13'),
  crowd: hidden('low', 'split_votes', false),
});

/** Sample B's wording, pasted on 13 Oct (11, 11d, 22). */
export const pasted13 = (): Result => ({
  post: posts.pasted,
  gate: gatePass,
  score: score(54, 'uncertain', 54, '2026-10-13'),
  reasons: { baseline: 50, items: [bContent] },
  machine: { m: 54, c: 54, s: null, author: null, website_rating: null },
  fact_check: noFactCheck('2026-11-12', '2026-10-13T12:00:00Z'),
  crowd: hidden('low', 'no_votes', false),
  reasons_status: 'ready',
});

const ZERO_HASH = '0'.repeat(64);
const sampleHash = (n: number): string => n.toString(16).padStart(64, 'f');
const entry = (seq: number, day: string, before: number | null, after: number, machine: number, cause: HistoryEntry['cause'], onChain: boolean): HistoryEntry => ({
  v: 1,
  seq,
  at: `${day}T12:00:00Z`,
  day,
  before,
  after,
  cause,
  machine,
  prev_hash: seq === 1 ? ZERO_HASH : sampleHash(seq - 1),
  entry_hash: cause === 'votes' && !onChain ? null : sampleHash(seq),
  chain_status: onChain ? 'on_chain' : 'pending',
  recorded_at: onChain ? `${day}T12:15:00Z` : null,
  tx_hash: onChain ? TX_HASH : null,
  explorer_url: onChain ? TX : null,
});

export const history = {
  b13: { post_id: ids.b, post_key: 'b'.repeat(64), entries: [entry(2, '2026-10-13', 48, 51, 48, 'votes', true), entry(1, '2026-10-12', null, 48, 48, 'first_check', true)] },
  b14: {
    post_id: ids.b,
    post_key: 'b'.repeat(64),
    entries: [entry(3, '2026-10-14', 51, 10, 48, 'fact_check', false), entry(2, '2026-10-13', 48, 51, 48, 'votes', true), entry(1, '2026-10-12', null, 48, 48, 'first_check', true)],
  },
  a13: { post_id: ids.a, post_key: 'a'.repeat(64), entries: [entry(2, '2026-10-13', 21, 10, 21, 'fact_check', true), entry(1, '2026-10-12', null, 21, 21, 'first_check', true)] },
  pasted13: { post_id: ids.pasted, post_key: 'c'.repeat(64), entries: [entry(1, '2026-10-13', null, 54, 54, 'first_check', true)] },
} satisfies Record<string, History>;

export const user = (provider: 'password' | 'google' = 'password'): User => ({
  uid: 'sample-uid-0001',
  email: 'sample.reader@example.com',
  email_verified: true,
  display_name: provider === 'google' ? 'Sample Reader' : null,
  photo_url: null,
  reputation: 0.5,
  is_new_account: true,
  created_at: '2026-10-13T12:00:00Z',
});

/** Your votes on 14 Oct (19c, 26): newest first, with each post's Trust Index now. */
export const myVotes = (): VoteList => ({
  votes: [
    { post_id: 'x:1845000000000000004', vote: 'real', cast_at: '2026-10-14T12:10:00Z', author_handle: 'sample_weather_desk', text: 'Heavy rain will close the river path for three days from Friday, the city says.', trust_index: 44, band: 'uncertain' },
    { post_id: 'x:1845000000000000005', vote: 'fake', cast_at: '2026-10-14T12:05:00Z', author_handle: 'sample_transit_watch', text: 'The new tram line opens to passengers on 1 December, a month early.', trust_index: 62, band: 'uncertain' },
    { post_id: ids.b, vote: 'real', cast_at: '2026-10-13T12:05:00Z', author_handle: 'sample_city_news', text: BUSES, trust_index: 10, band: 'fake' },
  ],
});

/** Needs votes (24), fewest votes first. */
export const needsVotes = (): NeedsVotesList => ({
  posts: [
    { post_id: ids.b, author_handle: 'sample_city_news', text: BUSES, trust_index: 51, band: 'uncertain' },
    { post_id: 'x:1845000000000000004', author_handle: 'sample_weather_desk', text: 'Heavy rain will close the river path for three days from Friday, the city says.', trust_index: 44, band: 'uncertain' },
    { post_id: 'x:1845000000000000005', author_handle: 'sample_transit_watch', text: 'The new tram line opens to passengers on 1 December, a month early.', trust_index: 62, band: 'uncertain' },
    { post_id: 'x:1845000000000000006', author_handle: 'sample_campus_news', text: 'The university library will stay open all night during the exam weeks.', trust_index: 38, band: 'uncertain' },
  ],
});
