// Every panel state, rendered from the sample-data fixtures.
import * as f from '../../mock/fixtures.ts';
import type { Result } from '../api/types';
import type { Handlers, View } from '../panel/view';
import type { Sheet, SheetHandlers } from '../ui/sheets';

const noop = () => {};
export const on: Handlers = { check: noop, checkAnyway: noop, newCheck: noop, menu: noop, cancel: noop, vote: noop, details: noop, history: noop, back: noop, myVotes: noop, signOut: noop, deleteAccount: noop };
export const links = { howItWorks: 'https://crowdtrust.test/how-it-works.html', weighting: 'https://crowdtrust.test/how-it-works.html#evidence', privacy: 'https://crowdtrust.test/how-it-works.html#data' };

const voted = (): Result => ({ ...f.b13(true), ...f.b13Voted(), post: f.b13().post });
const draftB = { handle: 'sample_city_news', date: '2026-10-12T08:30:00Z', text: f.texts.buses, pasted: false };
const result = (r: Result, extra: Partial<Extract<View, { kind: 'result' }>> = {}): View => ({ kind: 'result', result: r, change: null, notice: null, isNewAccount: false, ...extra });

export const states: Record<string, View> = {
  '01-no-post-selected': { kind: 'start', text: '', alert: null },
  '03-checking-first-seconds': { kind: 'checking', draft: draftB, elapsed: 1000, typical: 10000 },
  '04-couldnt-read': { kind: 'unreadable', text: f.urls.unreadable },
  '05-no-checkable-claim': result(f.c13()),
  '06-scoring': { kind: 'checking', draft: draftB, elapsed: 4000, typical: 10000 },
  '07-fact-check-applies': result(f.a13()),
  '07d-how-this-score-was-built': { kind: 'details', result: f.a13(), history: f.history.a13 },
  '08-related-fact-check': result(f.b13Related()),
  '09-mostly-machine': result(f.b12()),
  '10-crowd-has-a-say': result(f.d13()),
  '11-pasted-text': result(f.pasted13()),
  '11d-how-this-score-was-built': { kind: 'details', result: f.pasted13(), history: f.history.pasted13 },
  '12-waiting-for-fact-check': result(f.b13(true)),
  '13-score-changed': result(f.b14(), { change: { from: 51, at: '2026-10-14T12:00:00Z', cause: 'fact_check' } }),
  '14e2-sign-in-cancelled': result(f.b13(), { notice: 'sign_in_cancelled' }),
  '15-vote-signed-in': result(f.b13(true)),
  '16-voted': result(voted(), { isNewAccount: true }),
  '16d-how-this-score-was-built': { kind: 'details', result: voted(), history: f.history.b13 },
  '17-cant-vote': result(f.b13(true), { notice: 'too_many_votes' }),
  '18-score-history': { kind: 'history', result: f.b14(), history: f.history.b14 },
  '19-account': { kind: 'account', email: 'sample.reader@example.com', provider: 'password' },
  '20-service-busy': { kind: 'start', text: f.texts.buses, alert: 'busy' },
  '20b-rate-limited': { kind: 'start', text: f.texts.buses, alert: 'rate_limited' },
};


export const sheetOn: SheetHandlers = { close: noop, google: noop, email: noop, agree: noop, submitEmail: noop, switchEmailMode: noop, verified: noop, resend: noop, differentEmail: noop, confirmDelete: noop };

/** States drawn with a sheet over the panel, in a 700 px window. */
export const sheets: Record<string, { view: View; sheet: Sheet }> = {
  '14-sign-in': { view: result(f.b13()), sheet: { kind: 'sign_in', vote: 'real' } },
  '14b-privacy-notice': { view: result(f.b13()), sheet: { kind: 'privacy', next: 'google' } },
  '14c-sign-up-email': { view: result(f.b13()), sheet: { kind: 'email', mode: 'sign_up', email: 'sample.reader@example.com', error: null } },
  '14d-verify-email': { view: result(f.b13()), sheet: { kind: 'verify', email: 'sample.reader@example.com', vote: 'real', notYet: false } },
  '14e-sign-in-failed': { view: result(f.b13()), sheet: { kind: 'failed', vote: 'real' } },
  '19b-delete-account': { view: states['19-account']!, sheet: { kind: 'delete' } },
};
