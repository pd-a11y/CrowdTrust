// Panel parts. Each returns the markup its screen file draws.
import type { Crowd, FactCheck, History, HistoryEntry, Post, Result, Score, VoteList } from '../api/types';
import { bandWord, barWidth, calibration, causeLabel, changeCause, day, leaning, percent, signed, votersSentence } from '../model/format';
import { h, type Child } from './h';
import { icon, marker } from './icons';

export interface Draft {
  handle: string | null;
  date: string | null;
  text: string;
  pasted: boolean;
}

export interface Change {
  from: number;
  at: string;
  cause: HistoryEntry['cause'];
}

const PASTE_NAME = 'Paste a link to a post, or the text itself';
const BAND_ICON = { fake: 'cancel-fill', uncertain: 'do_not_disturb_on-fill', real: 'check_circle-fill' } as const;

const time = (value: string, cls?: string) => {
  const d = day(value);
  return h('time', { class: cls, datetime: d.iso }, d.text);
};

const quote = (text: string) => h('span', { class: 'ct-quote' }, `“${text}”`);

export const link = (text: Child | Child[], href: string, attrs: Record<string, string> = {}) => h('a', { class: 'ct-link', href, ...attrs }, ...(Array.isArray(text) ? text : [text]));

export function explorerLink(url: string, ownLine = false) {
  return h(
    'a',
    { class: ownLine ? 'ct-link ct-status__link ct-status__link--own-line' : 'ct-link ct-status__link', href: url, target: '_blank', rel: 'noopener' },
    'View record',
    h('span', { class: 'ct-sr' }, ' on Sepolia Etherscan, opens in a new tab'),
  );
}

export function iconButton(label: string, name: Parameters<typeof icon>[0], onClick: EventListener) {
  return h('button', { class: 'ct-iconbutton', type: 'button', 'aria-label': label, onclick: onClick }, icon(name));
}

/** Menu opens a sheet (25, 25b); the flow sets aria-expanded while it is open. */
const menuButton = (onClick: EventListener) =>
  h('button', { class: 'ct-iconbutton', type: 'button', 'aria-label': 'Menu', 'aria-haspopup': 'dialog', 'aria-expanded': 'false', onclick: onClick }, icon('menu'));

/* ------------------------------------------------------------- headers */

export function draftOf(post: Post): Draft {
  return { handle: post.author_handle, date: post.posted_at ?? post.first_checked_at, text: post.text, pasted: post.read_via !== 'oembed' };
}

/** Post header; `tools` adds New check and Menu. */
export function postHeader(draft: Draft, tools: { newCheck: EventListener; menu: EventListener } | null, tag: 'header' | 'section' = 'header') {
  const who = h(
    'span',
    { class: 'ct-post__who' },
    h('span', { class: 'ct-post__handle' }, draft.handle ? `@${draft.handle}` : 'Pasted text'),
    draft.date && time(draft.date, 'ct-post__date'),
  );
  const toolsEl = tools && h('span', { class: 'ct-post__tools' }, iconButton('New check', 'add', tools.newCheck), menuButton(tools.menu));
  return h(
    tag,
    { class: 'ct-post', 'aria-label': draft.handle ? 'Post being checked' : 'Pasted text being checked' },
    h('div', { class: 'ct-post__top' }, who, toolsEl),
    h('p', { class: 'ct-post__text' }, draft.text),
  );
}

export function newCheckHeader(menu: EventListener) {
  return h(
    'header',
    { class: 'ct-post' },
    h('div', { class: 'ct-post__top' }, h('div', { class: 'ct-post__who' }, h('h1', { class: 'ct-post__handle' }, 'New check')), h('span', { class: 'ct-post__tools' }, menuButton(menu))),
  );
}

export function appbar(title: string, back: EventListener) {
  return h(
    'header',
    { class: 'ct-appbar' },
    h('a', { class: 'ct-iconbutton', href: '#', 'aria-label': 'Back', onclick: back }, icon('arrow_back')),
    h('h1', { class: 'ct-appbar__title' }, title),
  );
}

/* ------------------------------------------------------------- paste box */

export interface PasteOptions {
  text: string;
  button: string;
  alert?: { key: string; rest: string } | null;
  hint?: boolean;
  /** 04: a visible label above the form names the box instead. */
  labelled?: boolean;
  onSubmit: (text: string) => void;
}

export function pasteForm({ text, button, alert, hint, labelled, onSubmit }: PasteOptions) {
  const box = h('textarea', { class: 'ct-paste__box', id: 'paste', name: 'paste', placeholder: PASTE_NAME });
  box.defaultValue = text;
  const form = h(
    'form',
    { class: 'ct-paste' },
    !labelled && h('label', { class: 'ct-sr', for: 'paste' }, PASTE_NAME),
    box,
    alert && h('p', { class: 'ct-alert', role: 'alert' }, icon('info-fill'), h('span', null, h('span', { class: 'ct-status__key' }, alert.key), ` ${alert.rest}`)),
    h('button', { class: 'ct-button ct-button--primary ct-button--block', type: 'submit' }, button),
    hint && h('p', { class: 'ct-paste__hint' }, 'Or right-click a post on X and choose Check with CrowdTrust.'),
  );
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    onSubmit(box.value);
  });
  return form;
}

/* ------------------------------------------------------------- messages */

export function progressBlock(elapsed: number, typical: number, onCancel: EventListener) {
  const f = Math.min(elapsed / typical, 0.9);
  const hint = elapsed >= 20000 ? 'Taking longer than usual' : elapsed >= 3000 ? `Usually about ${Math.round(typical / 1000)} seconds` : '';
  return h(
    'section',
    { class: 'ct-group ct-message', 'aria-labelledby': 'checking-title' },
    h('h1', { class: 'ct-message__title', id: 'checking-title' }, 'Checking this post…'),
    h(
      'div',
      {
        class: 'ct-progress',
        role: 'progressbar',
        'aria-labelledby': 'checking-title',
        'aria-describedby': 'checking-hint',
        'aria-valuemin': '0',
        'aria-valuemax': '100',
        'aria-valuenow': String(Math.round(f * 100)),
        'data-ct-elapsed': String(elapsed),
        'data-ct-typical': String(typical),
        'data-ct-cancel': 'checking-cancel',
      },
      h('span', { class: 'ct-progress__fill', style: `width: ${Math.round(f * 100)}%` }),
    ),
    h('p', { class: 'ct-progress__hint', id: 'checking-hint', role: 'status' }, hint),
    h('button', { class: 'ct-button ct-progress__cancel', id: 'checking-cancel', type: 'button', hidden: elapsed < 20000, onclick: onCancel }, 'Cancel'),
  );
}

export function gateMessage(result: Result, onCheckAnyway: EventListener) {
  return h(
    'section',
    { class: 'ct-group ct-message' },
    h('h1', { class: 'ct-message__title' }, 'No checkable claim'),
    result.gate.reason && h('p', { class: 'ct-message__body' }, result.gate.reason),
    h('button', { class: 'ct-button ct-button--primary', type: 'button', onclick: onCheckAnyway }, 'Check anyway'),
  );
}

/* ------------------------------------------------------------- verdict */

export function strip(score: number, band: Score['band']) {
  const zone = (b: Score['band']) => h('span', { class: `ct-strip__zone ct-strip__zone--${b}${b === band ? ' is-current' : ''}` }, bandWord[b]);
  return h(
    'div',
    { class: 'ct-strip', 'data-ct-score': String(score), style: `--ct-score: ${score}`, 'aria-hidden': 'true' },
    marker(),
    h('div', { class: 'ct-strip__zones' }, zone('fake'), zone('uncertain'), zone('real')),
  );
}

export function verdict(result: Result, change: Change | null, heading: 'h1' | 'h3' = 'h1') {
  const score = result.score!;
  const fc = result.fact_check;
  const applied = score.basis === 'fact_check' && fc?.applies;
  const title = document.createElement(heading);
  title.className = 'ct-sr';
  title.id = 'verdict-title';
  title.textContent = `Trust Index ${score.trust_index} out of 100: ${bandWord[score.band]}`;
  return h(
    'section',
    { class: 'ct-group ct-verdict', 'aria-labelledby': 'verdict-title' },
    title,
    result.gate.overridden && status('info-fill', 'Checked anyway.', 'This post may not make a factual claim.', 'ct-status ct-verdict__note ct-status--top'),
    h(
      'div',
      { 'aria-hidden': 'true' },
      h('p', { class: 'ct-label' }, 'Trust Index'),
      h(
        'p',
        { class: 'ct-verdict__row' },
        h('span', { class: 'ct-verdict__score' }, h('span', { class: 'ct-verdict__num' }, score.trust_index), h('span', { class: 'ct-verdict__max' }, '/100')),
        h('span', { class: 'ct-verdict__band' }, icon(BAND_ICON[score.band], `ct-tone-${score.band}`), bandWord[score.band]),
      ),
    ),
    applied
      ? h('p', { class: 'ct-verdict__line' }, 'Rated ', quote(fc.rating_text ?? ''), ` by ${fc.publisher_name}.`)
      : h('p', { class: 'ct-verdict__line' }, calibration(score.trust_index)),
    applied && fc.review_url && h('p', { class: 'ct-verdict__link' }, link('Read the fact-check', fc.review_url)),
    strip(score.trust_index, score.band),
    change && h('p', { class: 'ct-verdict__change' }, `Changed from ${change.from} on ${day(change.at).text}: ${changeCause[change.cause]}.`),
  );
}

/* ------------------------------------------------------------- why */

export interface Nav {
  details: EventListener;
  history: EventListener;
}

const navLinks = (nav: Nav) =>
  h('p', { class: 'ct-links' }, h('a', { class: 'ct-link', href: '#', onclick: nav.details }, 'How this score was built'), h('a', { class: 'ct-link', href: '#', onclick: nav.history }, 'Score history'));

function reasonRow(name: Child[], effect: number, largest: number) {
  const width = barWidth(effect, largest);
  return h(
    'div',
    { class: 'ct-reason' },
    h('span', { class: 'ct-reason__name' }, ...name),
    h('span', { class: 'ct-reason__bar', 'aria-hidden': 'true' }, effect !== 0 && h('span', { class: 'ct-reason__fill', style: `${effect < 0 ? 'right' : 'left'}: 50%; width: ${width}px` })),
    h('span', { class: effect === 0 ? 'ct-reason__value ct-reason__value--zero' : 'ct-reason__value' }, signed(effect)),
  );
}

/** Before voting only the weight level shows (FR-VT-5). */
function votersRow(crowd: Crowd, effect: number | null, largest: number) {
  const name = (sub: string) => ['Voters', h('span', { class: 'ct-reason__sub' }, sub)];
  if (effect !== null && crowd.weight !== null) return reasonRow(name(`${percent(crowd.weight)} weight`), effect, largest);
  if (crowd.low_weight_reason === 'no_votes') return reasonRow(name('no votes yet'), 0, largest);
  return h('div', { class: 'ct-reason' }, h('span', { class: 'ct-reason__name' }, ...name(`${crowd.weight_level} weight`)), h('span', { class: 'ct-reason__later' }, 'Shown after you vote'));
}

export function relatedFactCheck(fc: FactCheck) {
  return h(
    'div',
    { class: 'ct-factcheck ct-factcheck--related', role: 'group', 'aria-label': 'Related fact-check' },
    h('p', { class: 'ct-factcheck__meta' }, h('span', null, 'Related fact-check'), h('span', null, fc.publisher_name), fc.review_date && time(fc.review_date)),
    h(
      'p',
      { class: 'ct-factcheck__claim' },
      fc.review_url ? link([fc.claim_text, h('span', { class: 'ct-sr' }, ', read the fact-check')], fc.review_url) : fc.claim_text,
    ),
    h('p', { class: 'ct-factcheck__note' }, 'Rated ', quote(fc.rating_text ?? ''), '. It doesn’t change this score.'),
  );
}

export function reasons(result: Result, nav: Nav) {
  const items = result.reasons?.items ?? [];
  const by = (f: string) => items.find((i) => i.factor === f);
  const largest = Math.max(0, ...items.map((i) => Math.abs(i.effect)));
  const source = by('source');
  const content = by('content');
  const crowd = result.crowd;
  const fc = result.fact_check;
  return h(
    'section',
    { class: 'ct-group ct-reasons', 'aria-labelledby': 'reasons-title' },
    h('h2', { class: 'ct-label', id: 'reasons-title' }, 'What moved it from 50'),
    h(
      'div',
      { class: 'ct-reasons__grid' },
      source && reasonRow(['Author’s record'], source.effect, largest),
      content && reasonRow(['Post text'], content.effect, largest),
      crowd && votersRow(crowd, by('crowd')?.effect ?? null, largest),
    ),
    navLinks(nav),
    fc?.found && !fc.applies && relatedFactCheck(fc),
  );
}

export function why(result: Result, nav: Nav) {
  const fc = result.fact_check!;
  const blended = result.score!.blended_index;
  return h(
    'section',
    { class: 'ct-group ct-why', 'aria-label': 'Why' },
    h('div', { class: 'ct-factcheck' }, h('p', { class: 'ct-factcheck__meta' }, h('span', null, fc.publisher_name), fc.review_date && time(fc.review_date)), h('p', { class: 'ct-factcheck__claim' }, fc.claim_text)),
    h('p', { class: 'ct-without' }, 'Without the fact-check, it would be ', h('span', { class: 'ct-nowrap' }, `${blended} (${leaning(blended)}).`)),
    navLinks(nav),
  );
}

/* ------------------------------------------------------------- act */

export const status = (name: Parameters<typeof icon>[0], key: string, rest = '', cls = 'ct-status') =>
  h('p', { class: cls }, icon(name), h('span', null, h('span', { class: 'ct-status__key' }, key), rest && ` ${rest}`));

export type Notice = 'sign_in_cancelled' | 'too_many_votes';

export interface ActOptions {
  notice: Notice | null;
  isNewAccount: boolean;
  onVote: (vote: 'real' | 'fake') => void;
}

export function voteGroup(onVote: ActOptions['onVote']) {
  return h(
    'div',
    { class: 'ct-vote', role: 'group', 'aria-labelledby': 'vote-question' },
    icon('how_to_vote-fill'),
    h(
      'div',
      { class: 'ct-vote__row' },
      h('p', { class: 'ct-vote__question', id: 'vote-question' }, 'Fake or Real?'),
      h(
        'div',
        { class: 'ct-vote__buttons' },
        h('button', { class: 'ct-button ct-button--vote', type: 'button', onclick: () => onVote('fake') }, icon('cancel'), 'Fake'),
        h('button', { class: 'ct-button ct-button--vote', type: 'button', onclick: () => onVote('real') }, icon('check_circle'), 'Real'),
      ),
    ),
  );
}

export function act(result: Result, { notice, isNewAccount, onVote }: ActOptions) {
  const crowd = result.crowd!;
  const fc = result.fact_check;
  const closed = crowd.cannot_vote_reason === 'verdict_published';
  const voted = crowd.user_vote && `You voted ${bandWord[crowd.user_vote]}.`;
  const lines: Child[] = [];
  if (closed) {
    if (voted) lines.push(status('check_circle-fill', voted));
    lines.push(status('lock-fill', 'Voting closed.', 'Votes no longer change this score.'));
  } else {
    if (notice === 'sign_in_cancelled') lines.push(status('info-fill', 'Sign-in cancelled.', 'Your vote wasn’t sent.'));
    else if (fc && !fc.applies && fc.next_recheck_at) lines.push(status('schedule-fill', 'No fact-check yet.', 'Rechecked daily.'));
    if (voted) lines.push(status('check_circle-fill', voted, isNewAccount ? 'New accounts carry less weight.' : ''));
    else if (notice === 'too_many_votes' || crowd.cannot_vote_reason === 'rate_limited') lines.push(status('pause_circle-fill', 'Too many votes.', 'Try again later.'));
    else lines.push(voteGroup(onVote));
  }
  return h('section', { class: 'ct-act', 'aria-label': 'Status and vote' }, ...lines);
}

/* ------------------------------------------------------------- details and history */

const ledgerRow = (name: string, value: Child, text?: Child | Child[], kind = '', word = false) =>
  h(
    'li',
    { class: kind ? `ct-ledger__row ct-ledger__row--${kind}` : 'ct-ledger__row' },
    h('p', { class: 'ct-ledger__head' }, h('span', null, name), h('span', { class: word ? 'ct-ledger__value ct-ledger__value--word' : 'ct-ledger__value' }, value)),
    text && h('p', { class: 'ct-ledger__text' }, ...(Array.isArray(text) ? text : [text])),
  );

/** The record line for the score shown: its newest history entry. */
export function recordLine(history: History | null, cls: string, ownLine: boolean) {
  const newest = history?.entries[0];
  if (!newest) return null;
  if (newest.chain_status === 'pending' || !newest.explorer_url) return status('schedule-fill', 'Pending', '', cls);
  return h(
    'p',
    { class: cls },
    icon('link'),
    h('span', null, h('span', { class: 'ct-status__key' }, ownLine ? `Recorded on Ethereum on ${day(newest.recorded_at ?? newest.at).text}.` : 'On chain'), explorerLink(newest.explorer_url, ownLine)),
  );
}

export function ledger(result: Result, history: History | null) {
  const items = result.reasons?.items ?? [];
  const by = (f: string) => items.find((i) => i.factor === f);
  const score = result.score!;
  const machine = result.machine!;
  const crowd = result.crowd!;
  const fc = result.fact_check!;
  const source = by('source');
  const content = by('content');
  const crowdItem = by('crowd');
  const rows: Child[] = [ledgerRow('Starting point', result.reasons?.baseline ?? 50, null, 'sub')];
  rows.push(source ? ledgerRow('Author’s record', signed(source.effect), source.label) : ledgerRow('Author’s record', 'none', 'Pasted text has no author, so there is no record to score.', '', true));
  if (content) rows.push(ledgerRow('Post text', signed(content.effect), content.label));
  rows.push(ledgerRow('Model score', machine.m, null, 'sub'));
  if (crowdItem) rows.push(ledgerRow('Voters', signed(crowdItem.effect), votersSentence(crowd)));
  else if (crowd.low_weight_reason === 'no_votes') rows.push(ledgerRow('Voters', '0', 'No votes yet. Voters gain weight as votes add up and agree.'));
  else rows.push(ledgerRow('Voters', `${crowd.weight_level} weight`, 'Shown after you vote.', '', true));
  if (score.basis === 'fact_check' && fc.applies) {
    rows.push(ledgerRow('Without the fact-check', score.blended_index, null, 'sub'));
    rows.push(ledgerRow('Fact-check', score.trust_index, ['Rated ', quote(fc.rating_text ?? ''), ` by ${fc.publisher_name}${fc.review_date ? ` on ${day(fc.review_date).text}` : ''}.`]));
  } else {
    rows.push(ledgerRow('Fact-check', 'none yet', fc.recheck_until ? `Rechecked daily until ${day(fc.recheck_until).text}.` : null, '', true));
  }
  rows.push(ledgerRow('Trust Index', score.trust_index, null, 'total'));
  const record = recordLine(history, 'ct-status ct-status--top', true);
  if (record) rows.push(h('li', { class: 'ct-ledger__row ct-ledger__row--record' }, record));
  return h('section', { class: 'ct-group' }, h('ol', { class: 'ct-ledger', 'aria-label': 'Every step from 50, in order' }, ...rows));
}

export function historyList(history: History, howItWorksUrl: string) {
  const item = (e: HistoryEntry) =>
    h(
      'li',
      { class: 'ct-history__item' },
      time(e.at, 'ct-history__date'),
      h(
        'div',
        null,
        e.before === null
          ? h('p', { class: 'ct-history__change' }, e.after)
          : h('p', { class: 'ct-history__change' }, h('span', { 'aria-hidden': 'true' }, e.before), icon('arrow_forward'), h('span', { 'aria-hidden': 'true' }, e.after), h('span', { class: 'ct-sr' }, `From ${e.before} to ${e.after}`)),
        h('p', { class: 'ct-history__cause' }, causeLabel[e.cause]),
        recordLine({ post_id: history.post_id, entries: [e] }, 'ct-status ct-history__record', false),
      ),
    );
  return h(
    'section',
    { class: 'ct-group' },
    h('ol', { class: 'ct-history', 'aria-label': 'Every change to this score, newest first' }, ...history.entries.map(item)),
    h('p', { class: 'ct-history__note' }, 'Each change is also recorded on Ethereum, so this history can’t be quietly rewritten. ', link('How it works', howItWorksUrl)),
  );
}

/* ------------------------------------------------------------- post rows: Needs votes (24), Your votes (19c, 26) */

export interface RowPost {
  author_handle: string | null;
  text: string;
  trust_index: number;
  band: Score['band'];
}

/** A real space follows the handle, so the row reads and copies as words. */
export const rowText = (post: RowPost) => [h('span', { class: 'ct-needs__handle' }, post.author_handle ? `@${post.author_handle}` : 'Pasted text'), ` ${post.text}`];

export const rowScore = (post: RowPost) =>
  h(
    'p',
    { class: 'ct-needs__score' },
    h('span', { class: 'ct-needs__num' }, post.trust_index),
    h('span', { class: 'ct-band' }, icon(BAND_ICON[post.band], `ct-tone-${post.band}`), bandWord[post.band]),
    h('span', { class: 'ct-sr' }, `, Trust Index ${post.trust_index} out of 100`),
  );

/** `open` handles the panel's rows; on the website each row is a link to `hrefFor(postId)`. */
export function voteRows(votes: VoteList['votes'], open: ((postId: string) => void) | null, hrefFor?: (postId: string) => string) {
  return h(
    'ul',
    { class: 'ct-needs ct-needs--links' },
    ...votes.map((v) => {
      const d = day(v.cast_at);
      return h(
        'li',
        { class: 'ct-needs__row' },
        h('p', { class: 'ct-needs__text' }, h('a', { class: 'ct-needs__link', href: hrefFor?.(v.post_id) ?? '#', onclick: open ? (e: Event) => (e.preventDefault(), open(v.post_id)) : null }, ...rowText(v))),
        h('p', { class: 'ct-needs__you' }, `You voted ${v.vote === 'real' ? 'Real' : 'Fake'} on `, h('time', { class: 'ct-nowrap', datetime: d.iso }, d.text), '.'),
        rowScore(v),
      );
    }),
  );
}
