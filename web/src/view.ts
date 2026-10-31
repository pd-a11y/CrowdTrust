// The panel's views laid out as website pages: 22 for results, the 21 hero for the paste box (G8, G13).
import type { Result } from '@shared/api/types';
import { day } from '@shared/model/format';
import { renderView, type Alert, type Handlers, type Links, type View } from '@shared/panel/view';
import { h, type Child } from '@shared/ui/h';
import { icon } from '@shared/ui/icons';
import { act, draftOf, gateMessage, progressBlock, reasons, verdict, why, type Draft } from '@shared/ui/parts';

const PASTE_NAME = 'Paste a link to a post, or the text itself';

const ALERTS: Record<Alert | 'unreadable', { key: string; rest: string }> = {
  busy: { key: 'CrowdTrust is busy right now.', rest: 'Your text is kept. Try again in a moment.' },
  rate_limited: { key: 'Too many checks in a short time.', rest: 'Try again in a few minutes.' },
  too_long: { key: 'This text is too long.', rest: 'Paste up to 5,000 characters.' },
  unreadable: { key: 'Couldn’t read this post.', rest: 'It may be private or deleted. Paste the text instead.' },
};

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

/** The home page's hero (21), also used for errors on the website. */
export function hero(text: string, alert: { key: string; rest: string } | null, onSubmit: (text: string) => void) {
  const box = h('textarea', { class: 'ct-paste__box', id: 'paste', name: 'paste', placeholder: PASTE_NAME });
  box.defaultValue = text;
  const form = h(
    'form',
    { class: 'ct-hero__card' },
    h('label', { class: 'ct-sr', for: 'paste' }, PASTE_NAME),
    box,
    alert && h('p', { class: 'ct-alert', role: 'alert' }, icon('info-fill'), h('span', null, h('span', { class: 'ct-status__key' }, alert.key), ` ${alert.rest}`)),
    h('button', { class: 'ct-button ct-button--primary', type: 'submit' }, alert ? 'Try again' : 'Check'),
  );
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    onSubmit(box.value);
  });
  return h(
    'section',
    { class: 'ct-hero' },
    h(
      'div',
      { class: 'ct-hero__inner' },
      h('h1', { class: 'ct-hero__title' }, 'Check a post before you share it.'),
      h('p', { class: 'ct-hero__lead' }, 'Paste a link to a post on X, or the text of any post. CrowdTrust weighs the evidence and shows where it balances, from 0 to 100.'),
      form,
    ),
  );
}

const checkAnother = () => h('p', { class: 'ct-status' }, icon('add'), h('span', null, h('span', { class: 'ct-status__key' }, h('a', { class: 'ct-link', href: './' }, 'Check another post'))));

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
  const actEl = act(result, { notice: view.notice, isNewAccount: view.isNewAccount, onVote: on.vote });
  actEl.append(checkAnother());
  return resultLayout(draft, [verdict(result, view.change), applied ? why(result, nav) : reasons(result, nav)], actEl);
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
      return h('main', null, hero(view.text, view.alert && ALERTS[view.alert], on.check));
    case 'unreadable':
      return h('main', null, hero(view.text, ALERTS.unreadable, on.check));
    case 'checking':
      return resultLayout(view.draft, [progressBlock(view.elapsed, view.typical, prevent(on.cancel))], null);
    case 'result':
      return resultPage(view.result, view, on);
    default:
      return inColumn(view, on, links);
  }
}
