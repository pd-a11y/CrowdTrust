// The panel's views laid out as website pages: 22 for results, the 21 hero for the paste box, 22b for a link with no result.
import type { Result, UnreadableReason } from '@shared/api/types';
import { day } from '@shared/model/format';
import { alertFor, isInputAlert, readAlert, renderView, type Alert, type Handlers, type Links, type View } from '@shared/panel/view';
import { h, type Child } from '@shared/ui/h';
import { icon } from '@shared/ui/icons';
import { act, draftOf, gateMessage, progressBlock, reasons, verdict, why, type Draft } from '@shared/ui/parts';
import type { Sheet } from '@shared/ui/sheets';

/** Errors go back to the home page, with the input kept and the message under it (21b). */
export const HOME_ERROR = 'ct:home-error';

/**
 * A message under the home's box. `invalid`: it is about what is in the box (01b, 01c, and a link that can't be used,
 * 21b), so the box is marked invalid and described by it, as 21b draws it; otherwise it is about the service (20 to 20e)
 * or about X not responding, and stands under the box on its own, as in the panel.
 */
export interface HomeMessage {
  key: string;
  rest: string;
  invalid: boolean;
}

/**
 * 21b: a link that can't be read, with the website's copy (UI package README, notes on 04 to 04d). Deleted or not found:
 * paste the text instead. X didn't respond, which says nothing about the post: the link stays, so Check tries again.
 * Private: only public posts are read. A link CrowdTrust doesn't open: what to paste instead. A reason this version
 * doesn't know offers the least, as a private post does, under Couldn't read this post.
 */
export function unreadableMessage(reason: UnreadableReason | null): HomeMessage {
  const message = (key: string, rest: string): HomeMessage => ({ key, rest, invalid: true });
  switch (reason) {
    case 'deleted':
      return message('Couldn’t read this post.', 'It may have been deleted. Paste the text instead.');
    case 'unavailable':
      // About X, not about what is in the box: the link is as good as it was, so the box isn't marked invalid.
      return { key: 'Couldn’t read this post.', rest: 'X didn’t respond. Check again in a moment.', invalid: false };
    case 'private':
      return message('This post is private.', 'CrowdTrust reads public posts only.');
    case 'unsupported_link':
      return message('Can’t use this link.', 'CrowdTrust reads links to posts on X. Paste the post’s own link, or its text.');
    default:
      return message('Couldn’t read this post.', 'CrowdTrust reads public posts only.');
  }
}

/** 01b and 01c, about what is in the box, and 20 to 20e, about the service: the panel's copy, under the home's box. */
export const alertMessage = (alert: Alert, text: string): HomeMessage => ({ ...alertFor(alert, text), invalid: isInputAlert(alert) });

/**
 * The ids the website's dialogs are named by, as its screens draw them: 26b, 27 to 27g, and 22c and 22d. Sign in to vote
 * over a result isn't drawn yet; it is 27's dialog with 14's copy, so it takes 27's id.
 */
const DIALOG_TITLES: Partial<Record<Sheet['kind'], string>> = {
  vote_sign_in: 'signin-title',
  choose: 'signin-title',
  sign_in: 'signin-title',
  privacy: 'privacy-title',
  sign_up: 'signup-title',
  verify: 'verify-title',
  reset: 'reset-title',
  reset_sent: 'check-title',
  delete: 'delete-title',
  report: 'report-title',
  report_sent: 'report-title',
};

export const dialogTitleId = (sheet: Sheet): string => DIALOG_TITLES[sheet.kind] ?? 'sheet-title';

/** A check on the result page (Check anyway) that gives no result goes back to the home, where the message stands under the box. */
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

/** The post card's text, which Show all names in aria-controls (22). */
export const POST_TEXT = 'post-text';

/**
 * The website's post card: no ruler, full text. The boxed card of the result page ends with Show all, hidden while the
 * text is whole (22; 22g and 22h show it); the home's example has no such button.
 */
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
    h('p', { class: 'ct-post__text', id: boxed ? POST_TEXT : null }, draft.text),
    boxed && h('button', { class: 'ct-link ct-post__more', type: 'button', 'aria-expanded': 'false', 'aria-controls': POST_TEXT, hidden: true }, 'Show all'),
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

/** 20, 20b and 20d, for a result that was to be read: there is no text to keep. */
const NOT_READ: Record<ReturnType<typeof readAlert>, [title: string, body: string]> = {
  busy: ['CrowdTrust is busy right now.', 'Try again in a moment.'],
  rate_limited: ['Too many checks in a short time.', 'Try again in a minute.'],
  network: ['Can’t reach CrowdTrust.', 'Check your connection, then try again.'],
};

/** A result link whose result can't be read now, laid out as 22b: the page keeps its address, and Try again asks again. */
export function notRead(error: unknown, onRetry: () => void) {
  const [title, body] = NOT_READ[readAlert(error)];
  return h(
    'main',
    { class: 'ct-page' },
    h(
      'div',
      { class: 'ct-page__col ct-page__col--form ct-webnote' },
      h('div', { class: 'ct-article' }, h('h1', null, title), h('p', { class: 'ct-article__lead' }, body)),
      h('button', { class: 'ct-button ct-button--primary', type: 'button', onclick: onRetry }, 'Try again'),
    ),
  );
}

/** In the place of a list that couldn't be read (Your votes, Needs votes): the line of 22l. */
export const busyLine = () => h('p', { class: 'ct-alert', role: 'alert' }, icon('info-fill'), h('span', null, 'CrowdTrust is busy right now. Try again in a moment.'));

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

/** The panel's other sub-pages (account, votes) in the page column; the website opens How this score was built and Score history as dialogs (src/dialogs.ts). */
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
      return backHome(view.text, view.alert && alertMessage(view.alert, view.text));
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
