// Panel states (screens 01–25e) as one view model and one render function.
import { ApiError } from '../api/errors';
import type { History, Result, UnreadableReason, VoteList } from '../api/types';
import { toRequest } from '../model/input';
import { h } from '../ui/h';
import { icon } from '../ui/icons';
import { act, appbar, draftOf, gateMessage, historyList, ledger, newCheckHeader, pasteForm, postHeader, progressBlock, reasons, verdict, voteRows, why, type Change, type Draft, type Notice } from '../ui/parts';
import type { WordsState } from '../ui/words';

/**
 * Under the paste box: `empty` and `too_long` are about what is in the box (01b, 01c); the rest about the check: the
 * service is busy (20), too many checks (20b), a post that can't be checked (20c), no connection (20d), an answer this
 * version doesn't know (20e).
 */
export type Alert = 'empty' | 'too_long' | 'busy' | 'rate_limited' | 'check_failed' | 'network' | 'unknown';

export type View =
  | { kind: 'start'; text: string; alert: Alert | null }
  | { kind: 'unreadable'; text: string; reason: UnreadableReason | null }
  | { kind: 'checking'; draft: Draft; elapsed: number; typical: number }
  | { kind: 'result'; result: Result; change: Change | null; notice: Notice | null; isNewAccount: boolean; helpful: boolean | null }
  /**
   * How this score was built. `words` draws Which words mattered open in one of its states (16e to 16h); absent or
   * null, it is closed. Live, js/ct.js opens the section and the controller fills it in place, so this stays closed.
   */
  | { kind: 'details'; result: Result; history: History | null; words?: WordsState | null }
  | { kind: 'history'; result: Result; history: History }
  | { kind: 'account'; email: string; provider: 'password' | 'google'; cleared: boolean }
  | { kind: 'votes'; votes: VoteList };

export interface Handlers {
  check(text: string): void;
  checkAnyway(): void;
  newCheck(): void;
  menu(): void;
  cancel(): void;
  vote(vote: 'real' | 'fake'): void;
  details(): void;
  history(): void;
  back(): void;
  myVotes(): void;
  signOut(): void;
  deleteAccount(): void;
  openPost(postId: string): void;
  /** Was this explanation helpful? (FR-CL-7) */
  helpful(helpful: boolean): void;
  /** Clear data on this device (19d). */
  clearData(): void;
  /** Report a problem, from the website's result page (22); the panel's is in the Menu. */
  report(): void;
}

export interface Links {
  howItWorks: string;
  weighting: string;
  /** The privacy policy (30), which the account page opens in a new tab, as How it works. */
  privacy: string;
}

export const ALERTS: Record<Alert, { key: string; rest: string }> = {
  empty: { key: 'Nothing to check yet.', rest: 'Paste a link to a post, or the text itself.' },
  too_long: { key: 'Over 5,000 characters.', rest: 'Paste just the part that makes the claim.' },
  busy: { key: 'CrowdTrust is busy right now.', rest: 'Your text is kept. Try again in a moment.' },
  rate_limited: { key: 'Too many checks in a short time.', rest: 'Try again in a minute.' },
  check_failed: { key: 'CrowdTrust can’t check this post.', rest: 'The service is working, so trying again won’t help. Change the text, or check another post.' },
  network: { key: 'Can’t reach CrowdTrust.', rest: 'Your text is kept. Check your connection, then try again.' },
  unknown: { key: 'This version can’t show the answer.', rest: 'Your text is kept. Update CrowdTrust, then try again.' },
};

/** The alert for what is in the box: after a link or a right-click there is no text to change, so 20c ends at “won’t help.” */
export function alertFor(alert: Alert, text: string): { key: string; rest: string } {
  if (alert === 'check_failed' && toRequest(text)?.url !== undefined) return { ...ALERTS.check_failed, rest: 'The service is working, so trying again won’t help.' };
  return ALERTS[alert];
}

/** Why a stored result can't be read now: too many checks (20b), no connection (20d), otherwise busy (20). */
export function readAlert(e: unknown): 'busy' | 'rate_limited' | 'network' {
  const code = e instanceof ApiError ? e.code : null;
  return code === 'network' || code === 'rate_limited' ? code : 'busy';
}

/** A message about the box itself: the box is checked before anything is sent, and what was pasted stays. */
export const isInputAlert = (alert: Alert | null): boolean => alert === 'empty' || alert === 'too_long';

export interface UnreadableCopy {
  title: string;
  body: string;
  /** The box's label, when the box stays; null for a post that is private, where there is no box. */
  label: string | null;
}

const PRIVATE = 'CrowdTrust reads public posts only, so it can’t check this one.';

/**
 * A link that can't be read (table 4.5, post_unreadable). Deleted or not found (04): paste the text instead. X didn't
 * respond (04b), which says nothing about the post: the link stays, so Check tries again. A link CrowdTrust doesn't open
 * (04d): the link stays, with what to paste instead. Private (04c): no paste box, only public posts are read (NFR-PR-3).
 * A reason this version doesn't know offers the least: 04c's layout under the title Couldn't read this post.
 */
export function unreadableCopy(reason: UnreadableReason | null): UnreadableCopy {
  switch (reason) {
    case 'deleted':
      return { title: 'Couldn’t read this post', body: 'It may have been deleted.', label: 'Paste the text instead' };
    case 'unavailable':
      return { title: 'Couldn’t read this post', body: 'X didn’t respond. Check again in a moment.', label: 'Paste the text instead' };
    case 'unsupported_link':
      return { title: 'Can’t use this link', body: 'CrowdTrust reads links to posts on X, not short links (t.co) or other sites.', label: 'Paste the post’s own link, or its text' };
    case 'private':
      return { title: 'This post is private', body: PRIVATE, label: null };
    default:
      return { title: 'Couldn’t read this post', body: PRIVATE, label: null };
  }
}

const prevent = (fn: () => void) => (e: Event) => {
  e.preventDefault();
  fn();
};

export function renderView(view: View, on: Handlers, links: Links): HTMLElement {
  const tools = { newCheck: prevent(on.newCheck), menu: prevent(on.menu) };
  const nav = { details: prevent(on.details), history: prevent(on.history) };
  const panel = (...children: (Node | null | false)[]) => h('div', { class: 'ct-panel' }, ...children);

  switch (view.kind) {
    case 'start': {
      const input = isInputAlert(view.alert);
      return panel(
        newCheckHeader(tools.menu),
        h(
          'main',
          { class: 'ct-result' },
          h(
            'section',
            { class: 'ct-group' },
            (!view.alert || input) && h('p', { class: 'ct-intro' }, 'Open a post on X, or paste a link or text below.'),
            pasteForm({
              text: view.text,
              button: view.alert && !input ? 'Try again' : 'Check',
              alert: view.alert && alertFor(view.alert, view.text),
              hint: !view.alert || input,
              invalid: input,
              another: view.alert === 'check_failed' ? on.newCheck : undefined,
              onSubmit: on.check,
            }),
          ),
        ),
      );
    }
    case 'unreadable': {
      const copy = unreadableCopy(view.reason);
      return panel(
        newCheckHeader(tools.menu),
        h(
          'main',
          { class: 'ct-result' },
          h(
            'section',
            { class: 'ct-group ct-message' },
            h('h2', { class: 'ct-message__title' }, copy.title),
            h('p', { class: 'ct-message__body' }, copy.body),
            !copy.label && h('button', { class: 'ct-button ct-button--primary', type: 'button', onclick: prevent(on.newCheck) }, 'Check another post'),
          ),
          copy.label && h('section', { class: 'ct-group' }, h('label', { class: 'ct-label', for: 'paste' }, copy.label), pasteForm({ text: view.text, button: 'Check', labelled: true, onSubmit: on.check })),
        ),
      );
    }
    case 'checking':
      return panel(postHeader(view.draft, tools), h('main', { class: 'ct-result' }, progressBlock(view.elapsed, view.typical, prevent(on.cancel))));
    case 'result': {
      const { result } = view;
      const header = postHeader(draftOf(result.post), tools);
      if (!result.score) return panel(header, h('main', { class: 'ct-result' }, gateMessage(result, prevent(on.checkAnyway))));
      const applied = result.score.basis === 'fact_check' && result.fact_check?.applies;
      const helpful = { answer: view.helpful, onAnswer: on.helpful };
      return panel(
        header,
        h(
          'main',
          { class: 'ct-result' },
          verdict(result, view.change),
          applied ? why(result, nav, helpful) : reasons(result, nav, helpful),
          act(result, { notice: view.notice, isNewAccount: view.isNewAccount, onVote: on.vote }),
        ),
      );
    }
    case 'details':
      return panel(
        appbar('How this score was built', prevent(on.back)),
        postHeader(draftOf(view.result.post), null, 'section'),
        h('main', { class: 'ct-result' }, ledger(view.result, view.history, view.words ?? null)),
      );
    case 'history':
      return panel(
        appbar('Score history', prevent(on.back)),
        postHeader(draftOf(view.result.post), null, 'section'),
        h('main', { class: 'ct-result' }, historyList(view.history, links.howItWorks)),
      );
    case 'account':
      return panel(
        appbar('Account', prevent(on.back)),
        h(
          'main',
          { class: 'ct-result ct-account' },
          h('p', { class: 'ct-account__email' }, view.email),
          h('p', { class: 'ct-account__via' }, view.provider === 'google' ? 'Signed in with Google' : 'Signed in with email'),
          h(
            'ul',
            { class: 'ct-account__links' },
            h('li', null, h('a', { class: 'ct-link', href: '#', onclick: prevent(on.myVotes) }, 'Your votes')),
            h(
              'li',
              null,
              h('a', { class: 'ct-link', href: links.weighting, target: '_blank', rel: 'noopener' }, 'How your vote is weighted', h('span', { class: 'ct-sr' }, ', opens in a new tab')),
              h('p', { class: 'ct-account__hint' }, 'New accounts start with a small weight.'),
            ),
            h('li', null, h('a', { class: 'ct-link', href: links.privacy, target: '_blank', rel: 'noopener' }, 'Privacy', h('span', { class: 'ct-sr' }, ', opens in a new tab'))),
          ),
          h('button', { class: 'ct-button ct-button--block', type: 'button', onclick: prevent(on.signOut) }, 'Sign out'),
          h('p', { class: 'ct-account__note' }, 'On a shared computer, sign out when you’re done.'),
          view.cleared
            ? h('p', { class: 'ct-status ct-account__done', role: 'status' }, icon('check_circle-fill'), h('span', null, 'Data on this device cleared.'))
            : h('button', { class: 'ct-button ct-button--text', type: 'button', onclick: prevent(on.clearData) }, 'Clear data on this device'),
          h('button', { class: 'ct-button ct-button--text', type: 'button', onclick: prevent(on.deleteAccount) }, 'Delete account'),
        ),
      );
    case 'votes':
      return panel(
        appbar('Your votes', prevent(on.back)),
        h(
          'main',
          { class: 'ct-result' },
          h('p', { class: 'ct-intro' }, view.votes.votes.length ? 'Posts you voted on, newest first.' : 'You haven’t voted yet.'),
          view.votes.votes.length > 0 && voteRows(view.votes.votes, on.openPost),
          view.votes.votes.length > 0 && h('p', { class: 'ct-quiet-line' }, 'Only you see this list.'),
        ),
      );
  }
}
