// Every panel state, rendered from the sample-data fixtures.
import * as f from '../../mock/fixtures.ts';
import type { Result, User } from '../api/types';
import type { Handlers, View } from '../panel/view';
import type { Sheet, SheetHandlers } from '../ui/sheets';
import type { WordsState } from '../ui/words';

const noop = () => {};
export const on: Handlers = {
  check: noop, checkAnyway: noop, newCheck: noop, menu: noop, cancel: noop, vote: noop, details: noop, history: noop, back: noop,
  myVotes: noop, signOut: noop, deleteAccount: noop, openPost: noop, helpful: noop, clearData: noop, report: noop,
};
export const links = { howItWorks: 'https://crowdtrust.test/how-it-works.html', weighting: 'https://crowdtrust.test/how-it-works.html#evidence', privacy: 'https://crowdtrust.test/privacy.html' };

const EMAIL = 'sample.reader@example.com';
const voted = (): Result => ({ ...f.b13(true), ...f.b13Voted(), post: f.b13().post });
const draftB = { handle: 'sample_city_news', date: '2026-10-12T08:30:00Z', text: f.texts.buses, pasted: false };
const result = (r: Result, extra: Partial<Extract<View, { kind: 'result' }>> = {}): View => ({ kind: 'result', result: r, change: null, notice: null, isNewAccount: false, helpful: null, ...extra });
const account = (me: User = f.user14(), cleared = false): View => ({ kind: 'account', email: EMAIL, provider: 'password', cleared, record: me.record });
/** 16d, with Which words mattered closed, or open in one of its states (16e to 16h). */
const details16d = (words: WordsState | null = null): View => ({ kind: 'details', result: voted(), history: f.history.b13, words });

/** Every side-panel state but 02 (an illustration), keyed by its screen file's name. */
export const states: Record<string, View> = {
  '01-no-post-selected': { kind: 'start', text: '', alert: null },
  '01b-nothing-to-check': { kind: 'start', text: '', alert: 'empty' },
  '01c-too-long': { kind: 'start', text: f.texts.article, alert: 'too_long' },
  '03-checking-first-seconds': { kind: 'checking', draft: draftB, elapsed: 1000, typical: 10000 },
  '04-couldnt-read': { kind: 'unreadable', text: f.urls.unreadable, reason: 'deleted' },
  '04b-x-didnt-respond': { kind: 'unreadable', text: f.urls.unavailable, reason: 'unavailable' },
  '04c-post-is-private': { kind: 'unreadable', text: f.urls.private, reason: 'private' },
  '04d-link-not-supported': { kind: 'unreadable', text: f.urls.shortLink, reason: 'unsupported_link' },
  '05-no-checkable-claim': result(f.c13()),
  '05b-checked-anyway': result(f.c13Anyway()),
  '06-scoring': { kind: 'checking', draft: draftB, elapsed: 4000, typical: 10000 },
  '06b-taking-longer': { kind: 'checking', draft: draftB, elapsed: 22000, typical: 10000 },
  '07-fact-check-applies': result(f.a13()),
  '07d-how-this-score-was-built': { kind: 'details', result: f.a13(), history: f.history.a13 },
  '08-related-fact-check': result(f.b13Related()),
  '09-mostly-machine': result(f.b12()),
  '09e-author-record-removed': result(f.b12Removed()),
  '09f-how-this-score-was-built': { kind: 'details', result: f.b12Removed(), history: f.history.b12Removed },
  '10-crowd-has-a-say': result(f.d13()),
  '10b-votes-split': result(f.d13Split()),
  '10c-mostly-crowd': result(f.d14()),
  '11-pasted-text': result(f.pasted13()),
  '11d-how-this-score-was-built': { kind: 'details', result: f.pasted13(), history: f.history.pasted13 },
  '12-waiting-for-fact-check': result(f.b13(true)),
  '12b-fact-checks-not-searched': result(f.b13NotSearched()),
  '12c-rechecks-ended': result(f.d13Nov()),
  '13-score-changed': result(f.b14(), { change: { from: 51, at: '2026-10-14T12:00:00Z', cause: 'fact_check' } }),
  '14e2-sign-in-cancelled': result(f.b13(), { notice: 'sign_in_cancelled' }),
  '15-vote-signed-in': result(f.b13(true)),
  '16-voted': result(voted(), { isNewAccount: true }),
  '16d-how-this-score-was-built': details16d(),
  // Which words mattered on 16d: the service asked, drawn at 4 s; the words; none for this post; the service busy.
  '16e-working-out-the-words': details16d({ kind: 'asking', elapsed: 4000 }),
  '16f-words-shown': details16d({ kind: 'shown', words: f.words.b }),
  '16g-words-not-available': details16d({ kind: 'unavailable' }),
  '16h-words-service-busy': details16d({ kind: 'busy' }),
  '17-cant-vote': result(f.b13(true), { notice: 'too_many_votes' }),
  '18-score-history': { kind: 'history', result: f.b14(), history: f.history.b14 },
  '19-account': account(),
  '19c-your-votes': { kind: 'votes', votes: f.myVotes() },
  '19c2-your-votes-settled': { kind: 'votes', votes: f.myVotes20Nov() },
  '19c3-no-votes-yet': { kind: 'votes', votes: { votes: [] } },
  '19d-data-cleared': account(f.user14(), true),
  '19e-new-account': account(f.user()),
  '19f-votes-settled': account(f.user20Nov()),
  '20-service-busy': { kind: 'start', text: f.texts.buses, alert: 'busy' },
  '20b-rate-limited': { kind: 'start', text: f.texts.buses, alert: 'rate_limited' },
  '20c-check-failed': { kind: 'start', text: f.texts.buses, alert: 'check_failed' },
  '20d-no-connection': { kind: 'start', text: f.texts.buses, alert: 'network' },
  '20e-unknown-answer': { kind: 'start', text: f.texts.buses, alert: 'unknown' },
};

export const sheetOn: SheetHandlers = {
  close: noop, back: noop, google: noop, email: noop, agree: noop, signIn: noop, signUp: noop, forgot: noop,
  account: noop, submit: noop, resendReset: noop, verified: noop, resend: noop, differentEmail: noop, confirmDelete: noop,
  newCheck: noop, report: noop, sendReport: noop,
};

/** States drawn with a sheet over the panel, in a 700 px window. `menu` marks the Menu button as expanded. */
export const sheets: Record<string, { view: View; sheet: Sheet; menu?: boolean }> = {
  '14-sign-in': { view: result(f.b13()), sheet: { kind: 'vote_sign_in', vote: 'real' } },
  '14b-privacy-notice': { view: result(f.b13()), sheet: { kind: 'privacy', next: 'google' } },
  '14c-sign-up-email': { view: result(f.b13()), sheet: { kind: 'sign_up', email: EMAIL, error: null } },
  '14d-verify-email': { view: result(f.b13()), sheet: { kind: 'verify', email: EMAIL, vote: 'real', notYet: false } },
  '14e-sign-in-failed': { view: result(f.b13()), sheet: { kind: 'failed', vote: 'real' } },
  '14f-sign-in-email': { view: result(f.b13()), sheet: { kind: 'sign_in', email: EMAIL, error: null } },
  '14g-reset-password': { view: result(f.b13()), sheet: { kind: 'reset', email: EMAIL, error: null } },
  '14h-check-email': { view: result(f.b13()), sheet: { kind: 'reset_sent', email: EMAIL } },
  '19b-delete-account': { view: account(), sheet: { kind: 'delete' } },
  '25-menu-signed-out': { view: result(f.b13()), sheet: { kind: 'menu', email: null, overResult: true }, menu: true },
  '25b-menu-signed-in': { view: result(f.b13(true)), sheet: { kind: 'menu', email: EMAIL, overResult: true }, menu: true },
  '25c-sign-in-from-menu': { view: result(f.b13()), sheet: { kind: 'choose', from: 'menu' } },
  '25d-report-a-problem': { view: result(f.a13()), sheet: { kind: 'report', factCheck: true, error: null } },
  '25e-report-sent': { view: result(f.a13()), sheet: { kind: 'report_sent' } },
};
