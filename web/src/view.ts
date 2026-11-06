// The panel's views laid out as website pages: 22 for results, the 21 hero for the paste box, 22b for a link with no result.
import type { Result, UnreadableReason } from '@shared/api/types';
import { day } from '@shared/model/format';
import { ALERTS, renderView, type Handlers, type Links, type View } from '@shared/panel/view';
import { h, type Child } from '@shared/ui/h';
import { icon } from '@shared/ui/icons';
import { act, draftOf, gateMessage, progressBlock, reasons, verdict, why, type Draft } from '@shared/ui/parts';

/** Errors go back to the home page, with the input kept and the message under it (21b). */
export const HOME_ERROR = 'ct:home-error';

export interface HomeMessage {
  key: string;
  rest: string;
}

/** 21b: a link that can't be read; 04b on the website: X didn't respond, so the link stays and Check tries again. */
export const unreadableMessage = (reason: UnreadableReason | null): HomeMessage => ({
  key: 'Couldn’t read this post.',
  rest: reason === 'unavailable' ? 'X didn’t respond. Check again in a moment.' : 'It may be private or deleted. Paste the text instead.',
});

function backHome(text: string, message: HomeMessage | null) {
  if (!text && !message) return h('main');
  sessionStorage.setItem(HOME_ERROR, JSON.stringify({ text, ...message }));
  location.replace('./');
  return h('main');
}

const prevent = (fn: () => void) => (e: Event) => {
  e.preventDefault();
  fn();
};

/** The website's post card: no ruler, full text. */
export function webPostHeader(draft: Draft, boxed: boolean) {
  const date = draft.date && day(draft.date);
  return h(
    'div',
    { class: boxed ? 'ct-post ct-post--plain ct-post--full ct-post--boxed' : 'ct-post ct-post--plain ct-post--full' },
    h(
      'div',
      { class: 'ct-post__top' },
      h('span', { class: 'ct-post__who' }, h('span', { class: 'ct-post__handle' }, draft.handle ? `@${draft.handle}` : 'Pasted text'), date && h('time', { class: 'ct-post__date', datetime: date.iso }, date.text)),
    ),
    h('p', { class: 'ct-post__text' }, draft.text),
  );
}

const checkAnother = () => h('p', { class: 'ct-status' }, icon('add'), h('span', null, h('span', { class: 'ct-status__key' }, h('a', { class: 'ct-link', href: './' }, 'Check another post'))));

/** Report a problem sits under Check another post on the result page and opens the panel's sheet as a dialog (FR-CL-8). */
const reportLine = (onReport: EventListener) => h('p', { class: 'ct-status' }, icon('flag'), h('span', null, h('a', { class: 'ct-link', href: '#', onclick: onReport }, 'Report a problem')));

function resultLayout(post: Draft, left: Child[], right: Node | null) {
  return h(
    'main',
    { class: 'ct-page ct-page--result' },
    h(
      'div',
      { class: 'ct-result-layout' },
      h('div', null, webPostHeader(post, true), h('div', { class: 'ct-result' }, ...left)),
      right && h('aside', { class: 'ct-actbox', 'aria-label': 'Fact-check and vote' }, right),
    ),
  );
}

function resultPage(result: Result, view: Extract<View, { kind: 'result' }>, on: Handlers) {
  const draft = draftOf(result.post);
  if (!result.score) return resultLayout(draft, [gateMessage(result, prevent(on.checkAnyway))], null);
  const nav = { details: prevent(on.details), history: prevent(on.history) };
  const applied = result.score.basis === 'fact_check' && result.fact_check?.applies;
  const helpful = { answer: view.helpful, onAnswer: on.helpful };
  const actEl = act(result, { notice: view.notice, isNewAccount: view.isNewAccount, onVote: on.vote });
  actEl.append(checkAnother(), reportLine(prevent(on.report)));
  return resultLayout(draft, [verdict(result, view.change), applied ? why(result, nav, helpful) : reasons(result, nav, helpful)], actEl);
}

/** 22b: a result link with no result behind it, because the post was never checked or its record was deleted (UC-12). */
export function notChecked(onCheck: () => void) {
  return h(
    'main',
    { class: 'ct-page' },
    h(
      'div',
      { class: 'ct-page__col ct-page__col--form ct-webnote' },
      h('div', { class: 'ct-article' }, h('h1', null, 'Not checked yet'), h('p', { class: 'ct-article__lead' }, 'There’s no result for this post yet. Check it now to see its Trust Index.')),
      h('a', { class: 'ct-button ct-button--primary', href: '#', onclick: prevent(onCheck) }, 'Check this post'),
    ),
  );
}

/** Sub-pages (details, history, account, votes): the panel's markup in the page column. */
function inColumn(view: View, on: Handlers, links: Links) {
  const panel = renderView(view, on, links);
  panel.querySelectorAll('.ct-post').forEach((p) => p.classList.add('ct-post--plain', 'ct-post--full', 'ct-post--boxed'));
  panel.querySelectorAll('main').forEach((m) => {
    const div = h('div', { class: m.className });
    div.append(...Array.from(m.childNodes));
    m.replaceWith(div);
  });
  return h('main', { class: 'ct-page' }, h('div', { class: 'ct-page__col' }, ...Array.from(panel.childNodes)));
}

export function renderWebView(view: View, on: Handlers, links: Links): HTMLElement {
  switch (view.kind) {
    case 'start':
      return backHome(view.text, view.alert && ALERTS[view.alert]);
    case 'unreadable':
      return backHome(view.text, unreadableMessage(view.reason));
    case 'checking':
      return resultLayout(view.draft, [progressBlock(view.elapsed, view.typical, prevent(on.cancel))], null);
    case 'result':
      return resultPage(view.result, view, on);
    default:
      return inColumn(view, on, links);
  }
}
