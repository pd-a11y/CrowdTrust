// Panel states (screens 01–25e) as one view model and one render function.
import type { History, Result, UnreadableReason, VoteList } from '../api/types';
import { h } from '../ui/h';
import { icon } from '../ui/icons';
import { act, appbar, draftOf, gateMessage, historyList, ledger, newCheckHeader, pasteForm, postHeader, progressBlock, reasons, verdict, voteRows, why, type Change, type Draft, type Notice } from '../ui/parts';

/** Under the paste box: `empty` and `too_long` are about what is in the box (01b, 01c); `busy` and `rate_limited` about the service (20, 20b). */
export type Alert = 'empty' | 'too_long' | 'busy' | 'rate_limited';

export type View =
  | { kind: 'start'; text: string; alert: Alert | null }
  | { kind: 'unreadable'; text: string; reason: UnreadableReason | null }
  | { kind: 'checking'; draft: Draft; elapsed: number; typical: number }
  | { kind: 'result'; result: Result; change: Change | null; notice: Notice | null; isNewAccount: boolean; helpful: boolean | null }
  | { kind: 'details'; result: Result; history: History | null }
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
  privacy: string;
}

export const ALERTS: Record<Alert, { key: string; rest: string }> = {
  empty: { key: 'Nothing to check yet.', rest: 'Paste a link to a post, or the text itself.' },
  too_long: { key: 'Over 5,000 characters.', rest: 'Paste just the part that makes the claim.' },
  busy: { key: 'CrowdTrust is busy right now.', rest: 'Your text is kept. Try again in a moment.' },
  rate_limited: { key: 'Too many checks in a short time.', rest: 'Try again in a few minutes.' },
};

/** A message about the box itself: the box is checked before anything is sent, and what was pasted stays. */
export const isInputAlert = (alert: Alert | null): boolean => alert === 'empty' || alert === 'too_long';

/** 04: a private or deleted post; 04b: X didn't respond, which says nothing about the post. */
export const unreadableBody = (reason: UnreadableReason | null): string => (reason === 'unavailable' ? 'X didn’t respond. Check again in a moment.' : 'It may be private or deleted.');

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
              alert: view.alert && ALERTS[view.alert],
              hint: !view.alert || input,
              invalid: input,
              onSubmit: on.check,
            }),
          ),
        ),
      );
    }
    case 'unreadable':
      return panel(
        newCheckHeader(tools.menu),
        h(
          'main',
          { class: 'ct-result' },
          h('section', { class: 'ct-group ct-message' }, h('h2', { class: 'ct-message__title' }, 'Couldn’t read this post'), h('p', { class: 'ct-message__body' }, unreadableBody(view.reason))),
          h('section', { class: 'ct-group' }, h('label', { class: 'ct-label', for: 'paste' }, 'Paste the text instead'), pasteForm({ text: view.text, button: 'Check', labelled: true, onSubmit: on.check })),
        ),
      );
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
        h('main', { class: 'ct-result' }, ledger(view.result, view.history)),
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
            h('li', null, h('a', { class: 'ct-link', href: links.privacy }, 'Privacy')),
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
