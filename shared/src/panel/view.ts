// Panel states (screens 01–20b) as one view model and one render function.
import type { History, Result, VoteList } from '../api/types';
import { day } from '../model/format';
import { h } from '../ui/h';
import { icon } from '../ui/icons';
import { act, appbar, draftOf, gateMessage, historyList, ledger, newCheckHeader, pasteForm, postHeader, progressBlock, reasons, verdict, why, type Change, type Draft, type Notice } from '../ui/parts';

export type Alert = 'busy' | 'rate_limited' | 'too_long';

export type View =
  | { kind: 'start'; text: string; alert: Alert | null }
  | { kind: 'unreadable'; text: string }
  | { kind: 'checking'; draft: Draft; elapsed: number; typical: number }
  | { kind: 'result'; result: Result; change: Change | null; notice: Notice | null; isNewAccount: boolean }
  | { kind: 'details'; result: Result; history: History | null }
  | { kind: 'history'; result: Result; history: History }
  | { kind: 'account'; email: string; provider: 'password' | 'google' }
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
}

export interface Links {
  howItWorks: string;
  weighting: string;
  privacy: string;
}

const ALERTS: Record<Alert, { key: string; rest: string }> = {
  busy: { key: 'CrowdTrust is busy right now.', rest: 'Your text is kept. Try again in a moment.' },
  rate_limited: { key: 'Too many checks in a short time.', rest: 'Try again in a few minutes.' },
  too_long: { key: 'This text is too long.', rest: 'Paste up to 5,000 characters.' },
};

const prevent = (fn: () => void) => (e: Event) => {
  e.preventDefault();
  fn();
};

export function renderView(view: View, on: Handlers, links: Links): HTMLElement {
  const tools = { newCheck: prevent(on.newCheck), menu: prevent(on.menu) };
  const nav = { details: prevent(on.details), history: prevent(on.history) };
  const panel = (...children: (Node | null | false)[]) => h('div', { class: 'ct-panel' }, ...children);

  switch (view.kind) {
    case 'start':
      return panel(
        newCheckHeader(tools.menu),
        h(
          'main',
          { class: 'ct-result' },
          h(
            'section',
            { class: 'ct-group' },
            !view.alert && h('p', { class: 'ct-intro' }, 'Open a post on X, or paste a link or text below.'),
            pasteForm({ text: view.text, button: view.alert ? 'Try again' : 'Check', alert: view.alert && ALERTS[view.alert], hint: !view.alert, onSubmit: on.check }),
          ),
        ),
      );
    case 'unreadable':
      return panel(
        newCheckHeader(tools.menu),
        h(
          'main',
          { class: 'ct-result' },
          h('section', { class: 'ct-group ct-message' }, h('h2', { class: 'ct-message__title' }, 'Couldn’t read this post'), h('p', { class: 'ct-message__body' }, 'It may be private or deleted.')),
          h('section', { class: 'ct-group' }, h('p', { class: 'ct-label' }, 'Paste the text instead'), pasteForm({ text: view.text, button: 'Check', onSubmit: on.check })),
        ),
      );
    case 'checking':
      return panel(postHeader(view.draft, tools), h('main', { class: 'ct-result' }, progressBlock(view.elapsed, view.typical, prevent(on.cancel))));
    case 'result': {
      const { result } = view;
      const header = postHeader(draftOf(result.post), tools);
      if (!result.score) return panel(header, h('main', { class: 'ct-result' }, gateMessage(result, prevent(on.checkAnyway))));
      const applied = result.score.basis === 'fact_check' && result.fact_check?.applies;
      return panel(
        header,
        h(
          'main',
          { class: 'ct-result' },
          verdict(result, view.change),
          applied ? why(result, nav) : reasons(result, nav),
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
            h('li', null, h('a', { class: 'ct-link', href: links.weighting }, 'How your vote is weighted'), h('p', { class: 'ct-account__hint' }, 'New accounts start with a small weight.')),
            h('li', null, h('a', { class: 'ct-link', href: links.privacy }, 'Privacy')),
          ),
          h('button', { class: 'ct-button ct-button--block', type: 'button', onclick: prevent(on.signOut) }, 'Sign out'),
          h('button', { class: 'ct-button ct-button--text', type: 'button', onclick: prevent(on.deleteAccount) }, 'Delete account'),
        ),
      );
    case 'votes':
      return panel(
        appbar('Your votes', prevent(on.back)),
        h(
          'main',
          { class: 'ct-result' },
          h(
            'section',
            { class: 'ct-group' },
            view.votes.votes.length
              ? h(
                  'ol',
                  { class: 'ct-history', 'aria-label': 'Your votes, newest first' },
                  ...view.votes.votes.map((v) => {
                    const d = day(v.cast_at);
                    return h(
                      'li',
                      { class: 'ct-history__item' },
                      h('time', { class: 'ct-history__date', datetime: d.iso }, d.text),
                      h(
                        'div',
                        null,
                        h('p', { class: 'ct-status' }, icon(v.vote === 'real' ? 'check_circle' : 'cancel'), h('span', null, h('span', { class: 'ct-status__key' }, v.vote === 'real' ? 'Real' : 'Fake'))),
                        h('p', { class: 'ct-history__cause' }, v.author_handle ? `@${v.author_handle}: ${v.text}` : v.text),
                      ),
                    );
                  }),
                )
              : h('p', { class: 'ct-intro' }, 'You haven\u2019t voted yet.'),
          ),
        ),
      );
  }
}
