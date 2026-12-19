// Panel parts. Each returns the markup its screen file draws.
import type { Crowd, FactCheck, History, HistoryEntry, Post, PrivateRecord, Result, Score, Settlement, VoteList } from '../api/types';
import { bandLine, bandWord, barWidth, calibrationNote, causeLabel, changeCause, day, percent, signed, votersSentence, weightLevel, withoutFactCheck } from '../model/format';
import { isBand } from '../model/known';
import { h, type Child } from './h';
import { icon, marker, type IconName } from './icons';
import { wordsParts, type WordsState } from './words';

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

export const PASTE_NAME = 'Paste a link to a post, or the text itself';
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

/* ------------------------------------------------------------- icon buttons and their tooltips */

/** Where a tooltip sits: centred under its button, or kept inside the panel at the start or end edge. */
export type TipSide = 'middle' | 'start' | 'end';

/** An icon button's name, shown on hover after `--ct-tip-delay` and at once on keyboard focus (README: Using it in the extension). */
export const tip = (label: string, side: TipSide = 'middle') => h('span', { class: side === 'middle' ? 'ct-tip' : `ct-tip ct-tip--${side}`, 'aria-hidden': 'true' }, label);

export function iconButton(label: string, name: IconName, onClick: EventListener, side: TipSide = 'middle') {
  return h('button', { class: 'ct-iconbutton', type: 'button', 'aria-label': label, onclick: onClick }, icon(name), tip(label, side));
}

/** Back, at the start edge of an app bar or a sheet head. */
export const backButton = (onClick: EventListener) => h('a', { class: 'ct-iconbutton', href: '#', 'aria-label': 'Back', onclick: onClick }, icon('arrow_back'), tip('Back', 'start'));

/** Menu opens a sheet (25, 25b); the flow sets aria-expanded while it is open. */
const menuButton = (onClick: EventListener) =>
  h('button', { class: 'ct-iconbutton', type: 'button', 'aria-label': 'Menu', 'aria-haspopup': 'dialog', 'aria-expanded': 'false', onclick: onClick }, icon('menu'), tip('Menu', 'end'));

/* ------------------------------------------------------------- headers */

export function draftOf(post: Post): Draft {
  return { handle: post.author_handle, date: post.posted_at ?? post.first_checked_at, text: post.text, pasted: post.read_via !== 'oembed' };
}

/** Post header; `tools` adds Check another post and Menu. */
export function postHeader(draft: Draft, tools: { newCheck: EventListener; menu: EventListener } | null, tag: 'header' | 'section' = 'header') {
  const who = h(
    'span',
    { class: 'ct-post__who' },
    h('span', { class: 'ct-post__handle' }, draft.handle ? `@${draft.handle}` : 'Pasted text'),
    draft.date && time(draft.date, 'ct-post__date'),
  );
  const toolsEl = tools && h('span', { class: 'ct-post__tools' }, iconButton('Check another post', 'add', tools.newCheck, 'end'), menuButton(tools.menu));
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
  return h('header', { class: 'ct-appbar' }, backButton(back), h('h1', { class: 'ct-appbar__title' }, title));
}

/* ------------------------------------------------------------- paste box */

export interface PasteOptions {
  text: string;
  /** The submit button: Check, or Try again under a message about the service (20, 20b, 20d, 20e). */
  button: string;
  alert?: { key: string; rest: string } | null;
  hint?: boolean;
  /** 04, 04b, 04d: a visible label above the form names the box instead. */
  labelled?: boolean;
  /** 01b, 01c: the message is about what is in the box, so the box is marked invalid and points to it. */
  invalid?: boolean;
  /**
   * 20c, a post that can't be checked: no Try again. The button is Check another post, which empties the box, and the
   * same text isn't sent again. Once the text is changed it is another post: the alert goes and the button is Check.
   */
  another?: () => void;
  onSubmit: (text: string) => void;
}

const DESCRIBED_BY = 'paste-note paste-keys';

/**
 * The paste box. Enter checks and Shift+Enter starts a new line: `js/ct.js` submits the form (Pass 7.8), and the box
 * says so to screen readers and asks touch keyboards for a Go key. The line under it says what is stored.
 */
export function pasteForm({ text, button, alert, hint, labelled, invalid, another, onSubmit }: PasteOptions) {
  const box = h('textarea', {
    class: 'ct-paste__box',
    id: 'paste',
    name: 'paste',
    placeholder: PASTE_NAME,
    'aria-invalid': invalid ? 'true' : null,
    enterkeyhint: 'go',
    'aria-describedby': invalid ? `paste-error ${DESCRIBED_BY}` : DESCRIBED_BY,
  });
  box.defaultValue = text;
  const sent = box.value;
  const message = alert && h('p', { class: 'ct-alert', id: invalid ? 'paste-error' : null, role: 'alert' }, icon('info-fill'), h('span', null, h('span', { class: 'ct-status__key' }, alert.key), ` ${alert.rest}`));
  const check = (label: string) => h('button', { class: 'ct-button ct-button--primary ct-button--block', type: 'submit' }, label);
  const action = another ? h('button', { class: 'ct-button ct-button--primary ct-button--block', type: 'button', onclick: () => another() }, 'Check another post') : check(button);
  const form = h(
    'form',
    { class: 'ct-paste' },
    !labelled && h('label', { class: 'ct-sr', for: 'paste' }, PASTE_NAME),
    box,
    h('p', { class: 'ct-paste__note', id: 'paste-note' }, h('span', null, 'Paste public posts only.'), ' ', h('span', null, 'Pasted text is stored with its result.')),
    h('p', { class: 'ct-sr', id: 'paste-keys' }, 'Press Enter to check. Shift and Enter starts a new line.'),
    message,
    action,
    hint && h('p', { class: 'ct-paste__hint' }, 'Or right-click a post on X and choose Check with CrowdTrust.'),
  );
  let again = !another;
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    if (again) onSubmit(box.value);
  });
  // Editing the box clears a message about it (01b, 01c).
  if (invalid) {
    box.addEventListener(
      'input',
      () => {
        box.removeAttribute('aria-invalid');
        box.setAttribute('aria-describedby', DESCRIBED_BY);
        message?.remove();
      },
      { once: true },
    );
  }
  // 20c: changed, the text is another post, so it can be checked as in 01.
  if (another) {
    const changed = () => {
      if (box.value === sent) return;
      box.removeEventListener('input', changed);
      again = true;
      message?.remove();
      action.replaceWith(check('Check'));
    };
    box.addEventListener('input', changed);
  }
  return form;
}

/* ------------------------------------------------------------- messages */

/** Checking this post… and the bar (03, 06, 06b). On the website's home (21c) the page's h1 is the hero's title, so it is an h2. */
export function progressBlock(elapsed: number, typical: number, onCancel: EventListener, heading: 'h1' | 'h2' = 'h1') {
  const f = Math.min(elapsed / typical, 0.9);
  const hint = elapsed >= 20000 ? 'Taking longer than usual' : elapsed >= 3000 ? `Usually about ${Math.round(typical / 1000)} seconds` : '';
  return h(
    'section',
    { class: 'ct-group ct-message', 'aria-labelledby': 'checking-title' },
    h(heading, { class: 'ct-message__title', id: 'checking-title' }, 'Checking this post…'),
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

/**
 * The line under the number is the band's definition; while no one has voted the calibration note follows on a muted
 * line (FR-MS-3). A fact-check keeps its rating, quoted, with Read the fact-check.
 */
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
      ? h('p', { class: 'ct-verdict__line' }, 'Rated ', quote(fc.rating_text ?? ''), fc.publisher ? ` by ${fc.publisher}.` : '.')
      : h('p', { class: 'ct-verdict__line' }, bandLine[score.band]),
    !applied && result.crowd?.low_weight_reason === 'no_votes' && h('p', { class: 'ct-verdict__calib' }, calibrationNote(score.trust_index)),
    applied && fc.review_url && h('p', { class: 'ct-verdict__link' }, link('Read the fact-check', fc.review_url)),
    strip(score.trust_index, score.band),
    change && h('p', { class: 'ct-verdict__change' }, changeLine(change)),
  );
}

/** "Changed from 51 on 14 Oct 2026: fact-check published." A cause this version has no words for is left out. */
function changeLine(change: Change): string {
  const cause = changeCause(change.cause);
  return `Changed from ${change.from} on ${day(change.at).text}${cause ? `: ${cause}` : ''}.`;
}

/* ------------------------------------------------------------- why */

export interface Nav {
  details: EventListener;
  history: EventListener;
}

/** Was this explanation helpful? (FR-CL-7): the answer so far, and where a new one goes. */
export interface HelpfulOptions {
  answer: boolean | null;
  onAnswer: (helpful: boolean) => void;
}

const navLinks = (nav: Nav) =>
  h('p', { class: 'ct-links' }, h('a', { class: 'ct-link', href: '#', onclick: nav.details }, 'How this score was built'), h('a', { class: 'ct-link', href: '#', onclick: nav.history }, 'Score history'));

/** The last line of every explanation: the question in muted text and two quiet thumb buttons. The chosen thumb fills and stays pressed. */
export function helpfulGroup({ answer, onAnswer }: HelpfulOptions) {
  const thumb = (label: string, value: boolean) => {
    const pressed = answer === value;
    const glyph = value ? icon(pressed ? 'thumb_up-fill' : 'thumb_up') : pressed ? icon('thumb_up-fill', '', true) : icon('thumb_down');
    return h('button', { class: 'ct-iconbutton', type: 'button', 'aria-pressed': String(pressed), 'aria-label': label, onclick: () => onAnswer(value) }, glyph, tip(label));
  };
  return h(
    'div',
    { class: 'ct-helpful', role: 'group', 'aria-labelledby': 'helpful-q' },
    h('p', { class: 'ct-helpful__q', id: 'helpful-q' }, 'Was this explanation helpful?'),
    thumb('Helpful', true),
    thumb('Not helpful', false),
    answer !== null && h('span', { class: 'ct-sr', role: 'status' }, 'Feedback sent.'),
  );
}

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

const sub = (text: string | null) => text && h('span', { class: 'ct-reason__sub' }, text);

/** Before voting only the weight level shows, or why it is low: divided (FR-VT-5). A level this version doesn't know is left out. */
function votersRow(crowd: Crowd, effect: number | null, largest: number) {
  if (effect !== null && crowd.weight !== null) return reasonRow(['Voters', sub(`${percent(crowd.weight)} weight`)], effect, largest);
  if (crowd.low_weight_reason === 'no_votes') return reasonRow(['Voters', sub('no votes yet')], 0, largest);
  const level = crowd.low_weight_reason === 'split_votes' ? 'divided' : weightLevel(crowd);
  return h('div', { class: 'ct-reason' }, h('span', { class: 'ct-reason__name' }, 'Voters', sub(level)), h('span', { class: 'ct-reason__later' }, 'Shown after you vote'));
}

/** 09e, 09f: the author asked for the record to be removed (NFR-PR-4, UC-12), so the post is scored without it. */
export const authorRemoved = (result: Result): boolean => !!result.machine?.author && result.machine.author.reputation === null;

/** 08. The API may give a review without a publisher or a rating (both may be null): what is missing is left out. */
export function relatedFactCheck(fc: FactCheck) {
  return h(
    'div',
    { class: 'ct-factcheck ct-factcheck--related', role: 'group', 'aria-label': 'Related fact-check' },
    h('p', { class: 'ct-factcheck__meta' }, h('span', null, 'Related fact-check'), fc.publisher && h('span', null, fc.publisher), fc.review_date && time(fc.review_date)),
    h(
      'p',
      { class: 'ct-factcheck__claim' },
      fc.review_url ? link([fc.claim_text, h('span', { class: 'ct-sr' }, ', read the fact-check')], fc.review_url) : fc.claim_text,
    ),
    h('p', { class: 'ct-factcheck__note' }, ...(fc.rating_text ? ['Rated ', quote(fc.rating_text), '. It doesn’t change this score.'] : ['It doesn’t change this score.'])),
  );
}

/**
 * What moved it from 50: the factors' exact contributions, which come with the score (Pass 7.8), at most four rows: the
 * author's record, the website, the post text and the voters (system design 4.1.6.2). The Website row is there only when
 * the result has a website item, which the design has no frame for yet. An author's record removed at the author's
 * request keeps its row, with "removed" and 0, so the reader sees that a factor is missing (09e).
 */
export function reasons(result: Result, nav: Nav, helpful: HelpfulOptions | null = null) {
  const items = result.reasons?.items ?? [];
  const by = (f: string) => items.find((i) => i.factor === f);
  // One scale for every bar: the largest effect of the items, the website's included.
  const largest = Math.max(0, ...items.map((i) => Math.abs(i.effect)));
  const source = by('source');
  const website = by('website');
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
      authorRemoved(result) ? reasonRow(['Author’s record', sub('removed')], 0, largest) : source && reasonRow(['Author’s record'], source.effect, largest),
      website && reasonRow(['Website'], website.effect, largest),
      content && reasonRow(['Post text'], content.effect, largest),
      crowd && votersRow(crowd, by('crowd')?.effect ?? null, largest),
    ),
    navLinks(nav),
    fc?.found && !fc.applies && relatedFactCheck(fc),
    helpful && helpfulGroup(helpful),
  );
}

export function why(result: Result, nav: Nav, helpful: HelpfulOptions | null = null) {
  const fc = result.fact_check!;
  return h(
    'section',
    { class: 'ct-group ct-why', 'aria-label': 'Why' },
    h(
      'div',
      { class: 'ct-factcheck' },
      h('p', { class: 'ct-factcheck__meta' }, fc.publisher && h('span', null, fc.publisher), fc.review_date && time(fc.review_date)),
      h('p', { class: 'ct-factcheck__claim' }, fc.claim_text),
    ),
    h('p', { class: 'ct-without' }, 'Without the fact-check, it would be ', h('span', { class: 'ct-nowrap' }, withoutFactCheck(result.score!))),
    navLinks(nav),
    helpful && helpfulGroup(helpful),
  );
}

/* ------------------------------------------------------------- act */

/** A status line: the icon, the key words in ink, then the rest, a string or text that starts with a string (12c's no-break date). */
export function status(name: IconName, key: string, rest: string | [string, ...Child[]] = '', cls = 'ct-status') {
  const [first, ...more] = typeof rest === 'string' ? [rest] : rest;
  return h('p', { class: cls }, icon(name), h('span', null, h('span', { class: 'ct-status__key' }, key), first && ` ${first}`, ...more));
}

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

/**
 * Whether the vote buttons are offered: the reader may vote, or what stands in the way starts from the buttons, signing
 * in (14) and verifying the email (14d). A reason this version doesn't know leaves them out, as any detail it doesn't
 * know is left out (system design 4.1.3, table 4.5), so a reader is never offered a vote the server would refuse.
 */
const offersVote = (crowd: Crowd): boolean => crowd.can_vote || crowd.cannot_vote_reason === 'signed_out' || crowd.cannot_vote_reason === 'email_not_verified';

/**
 * The day of a correction (system design 4.2.5; API v1.7): a fact-check matched to the wrong post was taken off it, and
 * the post takes no votes until the Malaysian day the server names. The design has no frame for it yet; the line is
 * built as 12c's, with its no-break date.
 */
const pausedLine = (reopensOn: string | null) =>
  status('pause_circle-fill', 'Fact-check removed.', reopensOn ? ['Voting reopens on ', h('span', { class: 'ct-nowrap' }, `${day(reopensOn).text}.`)] : 'Voting is paused for now.');

export function act(result: Result, { notice, isNewAccount, onVote }: ActOptions) {
  const crowd = result.crowd!;
  const fc = result.fact_check;
  const closed = crowd.cannot_vote_reason === 'verdict_published';
  const paused = crowd.cannot_vote_reason === 'voting_paused';
  const voted = crowd.user_vote && `You voted ${bandWord[crowd.user_vote]}.`;
  const lines: Child[] = [];
  if (closed) {
    if (voted) lines.push(status('check_circle-fill', voted));
    lines.push(status('lock-fill', 'Voting closed.', 'Votes no longer change this score.'));
  } else if (paused) {
    // A vote cast before the correction still counts in the corrected score, so its line is the open post's.
    if (voted) lines.push(status('check_circle-fill', voted, isNewAccount ? 'New accounts carry less weight.' : ''));
    lines.push(pausedLine(crowd.voting_reopens_on));
  } else {
    if (notice === 'sign_in_cancelled') lines.push(status('info-fill', 'Sign-in cancelled.', 'Your vote wasn’t sent.'));
    // A day to search again is named only while one is planned (API v1.12): after the thirty days it is 12c for every post.
    else if (fc && !fc.applies && fc.searched === false && fc.next_recheck_at) lines.push(status('schedule-fill', 'Fact-checks not searched yet.', 'Trying again tomorrow.'));
    else if (fc && !fc.applies && fc.next_recheck_at) lines.push(status('schedule-fill', 'No fact-check yet.', 'Rechecked daily.'));
    // 12c: thirty days without a fact-check, so the daily rechecks have ended; voting stays open (FR-CR-3).
    else if (fc && !fc.applies && fc.recheck_until) lines.push(status('schedule-fill', 'No fact-check found.', ['Daily rechecks ended on ', h('span', { class: 'ct-nowrap' }, `${day(fc.recheck_until).text}.`)]));
    if (voted) lines.push(status('check_circle-fill', voted, isNewAccount ? 'New accounts carry less weight.' : ''));
    else if (notice === 'too_many_votes' || crowd.cannot_vote_reason === 'rate_limited') lines.push(status('pause_circle-fill', 'Too many votes.', 'Try again later.'));
    else if (offersVote(crowd)) lines.push(voteGroup(onVote));
  }
  return h('section', { class: 'ct-act', 'aria-label': 'Status and vote' }, ...lines);
}

/* ------------------------------------------------------------- details and history */

/**
 * A step of the ledger. A value of null is a detail this version doesn't know, left out (README, 20d and 20e). `more`
 * follows the sentence: the Post text row's Which words mattered.
 */
const ledgerRow = (name: string, value: Child, text?: Child | Child[], kind = '', word = false, more: Child[] = []) =>
  h(
    'li',
    { class: kind ? `ct-ledger__row ct-ledger__row--${kind}` : 'ct-ledger__row' },
    h('p', { class: 'ct-ledger__head' }, h('span', null, name), value !== null && h('span', { class: word ? 'ct-ledger__value ct-ledger__value--word' : 'ct-ledger__value' }, value)),
    text && h('p', { class: 'ct-ledger__text' }, ...(Array.isArray(text) ? text : [text])),
    ...more,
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

/**
 * How this score was built: every step from 50, in order. The Website row, between Author's record and Post text, is
 * there only when the result has a website item, and its sentence is the item's label (system design 4.1.6.2). The Post
 * text row ends with Which words mattered, closed (07d, 09f, 11d, 16d) or, for the states 16e to 16h, open in `words`;
 * live, js/ct.js opens it and the controller fills it in place.
 */
export function ledger(result: Result, history: History | null, words: WordsState | null = null) {
  const items = result.reasons?.items ?? [];
  const by = (f: string) => items.find((i) => i.factor === f);
  const score = result.score!;
  const machine = result.machine!;
  const crowd = result.crowd!;
  const fc = result.fact_check!;
  const source = by('source');
  const website = by('website');
  const content = by('content');
  const crowdItem = by('crowd');
  const rows: Child[] = [ledgerRow('Starting point', result.reasons?.baseline ?? 50, null, 'sub')];
  if (authorRemoved(result)) rows.push(ledgerRow('Author’s record', 'removed', ['Removed at the author’s request, so it ', h('span', { class: 'ct-nowrap' }, 'isn’t scored.')], '', true));
  else if (source) rows.push(ledgerRow('Author’s record', signed(source.effect), source.label));
  else rows.push(ledgerRow('Author’s record', 'none', 'Pasted text has no author, so there is no record to score.', '', true));
  if (website) rows.push(ledgerRow('Website', signed(website.effect), website.label));
  if (content) rows.push(ledgerRow('Post text', signed(content.effect), content.label, '', false, wordsParts(words)));
  rows.push(ledgerRow('Model score', machine.m, null, 'sub'));
  if (crowdItem) rows.push(ledgerRow('Voters', signed(crowdItem.effect), votersSentence(crowd)));
  else if (crowd.low_weight_reason === 'no_votes') rows.push(ledgerRow('Voters', '0', 'No votes yet. Voters gain weight as votes add up and agree.'));
  else if (crowd.low_weight_reason === 'split_votes') rows.push(ledgerRow('Voters', 'low weight', 'The votes so far are divided. Shown after you vote.', '', true));
  else rows.push(ledgerRow('Voters', weightLevel(crowd), 'Shown after you vote.', '', true));
  if (score.basis === 'fact_check' && fc.applies) {
    rows.push(ledgerRow('Without the fact-check', score.blended_index, null, 'sub'));
    rows.push(ledgerRow('Fact-check', score.trust_index, ['Rated ', quote(fc.rating_text ?? ''), `${fc.publisher ? ` by ${fc.publisher}` : ''}${fc.review_date ? ` on ${day(fc.review_date).text}` : ''}.`]));
  } else if (fc.searched === false && fc.next_recheck_at) {
    rows.push(ledgerRow('Fact-check', 'not searched yet', `Searched again on ${day(fc.next_recheck_at).text}.`, '', true));
  } else {
    rows.push(ledgerRow('Fact-check', 'none yet', fc.recheck_until ? `Rechecked daily until ${day(fc.recheck_until).text}.` : null, '', true));
  }
  rows.push(ledgerRow('Trust Index', score.trust_index, null, 'total'));
  const record = recordLine(history, 'ct-status ct-status--top', true);
  if (record) rows.push(h('li', { class: 'ct-ledger__row ct-ledger__row--record' }, record));
  return h('section', { class: 'ct-group' }, h('ol', { class: 'ct-ledger', 'aria-label': 'Every step from 50, in order' }, ...rows));
}

/** Every change, newest first, with its cause; a cause this version has no words for is left out. */
export function historyList(history: History, howItWorksUrl: string) {
  const item = (e: HistoryEntry) => {
    const cause = causeLabel(e.cause);
    return h(
      'li',
      { class: 'ct-history__item' },
      time(e.at, 'ct-history__date'),
      h(
        'div',
        null,
        e.before === null
          ? h('p', { class: 'ct-history__change' }, e.after)
          : h('p', { class: 'ct-history__change' }, h('span', { 'aria-hidden': 'true' }, e.before), icon('arrow_forward'), h('span', { 'aria-hidden': 'true' }, e.after), h('span', { class: 'ct-sr' }, `From ${e.before} to ${e.after}`)),
        cause && h('p', { class: 'ct-history__cause' }, cause),
        recordLine({ post_id: history.post_id, post_key: history.post_key, entries: [e] }, 'ct-status ct-history__record', false),
      ),
    );
  };
  return h(
    'section',
    { class: 'ct-group' },
    h('ol', { class: 'ct-history', 'aria-label': 'Every change to this score, newest first' }, ...history.entries.map(item)),
    h('p', { class: 'ct-history__note' }, 'Each change is also recorded on Ethereum, so this history can’t be quietly rewritten. ', link('How it works', howItWorksUrl)),
  );
}

/* ------------------------------------------------------------- your vote weight: Account (19, 26) */

/**
 * The sentence of Your vote weight (system design 4.1.6.8). While none of the account's votes has been settled: how
 * weight starts and grows. After that: how many matched a published fact-check, None included, and how many didn't when
 * any did. These are counts; the weight itself has no number anywhere.
 */
function weightText({ new_account, matched, missed }: PrivateRecord) {
  const sentence = (start: string, end: string) => h('p', { class: 'ct-weight__text' }, `${start} `, h('span', { class: 'ct-nowrap' }, end));
  if (new_account) return sentence('New accounts start with a small weight. It grows when a vote of yours matches a', 'published fact-check.');
  const several = matched > 1;
  const start = `${matched === 0 ? 'None' : matched} of your votes matched${several ? '' : ' a'}`;
  const what = several ? 'fact-checks' : 'fact-check';
  return missed > 0 ? sentence(`${start} published`, `${what}; ${missed} didn’t.`) : sentence(start, `published ${what}.`);
}

/**
 * Your vote weight, under the email address: a region named by its title, with the link to How it works. Without a record
 * it has its title and its link only: the page is there before GET /me has answered, and stays so when it doesn't.
 */
export function weightBlock(record: PrivateRecord | null, href: string, newTab = false) {
  return h(
    'section',
    { class: 'ct-weight', 'aria-labelledby': 'weight-title' },
    h('h2', { class: 'ct-weight__title', id: 'weight-title' }, 'Your vote weight'),
    record && weightText(record),
    h(
      'a',
      { class: 'ct-link ct-weight__link', href, target: newTab && '_blank', rel: newTab && 'noopener' },
      'How your vote is weighted',
      newTab && h('span', { class: 'ct-sr' }, ', opens in a new tab'),
    ),
  );
}

/** Puts the sentence in a block that is drawn already: the page, its focus and a sheet open over it stay as they are. */
export function fillWeight(block: Element | null, record: PrivateRecord): void {
  block?.querySelector('.ct-weight__text')?.remove();
  block?.querySelector('.ct-weight__title')?.after(weightText(record));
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

/** The row's score and band; a band this version doesn't know is left out, and the row reads without it. */
export const rowScore = (post: RowPost) =>
  h(
    'p',
    { class: 'ct-needs__score' },
    h('span', { class: 'ct-needs__num' }, post.trust_index),
    isBand(post.band) && h('span', { class: 'ct-band' }, icon(BAND_ICON[post.band], `ct-tone-${post.band}`), bandWord[post.band]),
    h('span', { class: 'ct-sr' }, `, Trust Index ${post.trust_index} out of 100`),
  );

/** How a vote stands with a published fact-check (system design 4.1.6.8): an icon and words for each kind, and its class. */
const SETTLEMENT: Record<Settlement, { mark: string; glyph: IconName; words: string }> = {
  waiting: { mark: 'waiting', glyph: 'schedule-fill', words: 'Waiting for a fact-check.' },
  matched: { mark: 'matched', glyph: 'check', words: 'Matched the fact-check.' },
  missed: { mark: 'not-matched', glyph: 'close', words: 'Didn’t match the fact-check.' },
  not_counted: { mark: 'not-counted', glyph: 'block', words: 'Not counted for your weight.' },
  no_fact_check: { mark: 'no-fact-check', glyph: 'search_off', words: 'No fact-check found.' },
};

/** The last line of a row. A kind this version doesn't know, or none, is left out, and the row reads without it. */
function settlementLine(kind: Settlement | undefined) {
  if (kind === undefined || !Object.hasOwn(SETTLEMENT, kind)) return null;
  const { mark, glyph, words } = SETTLEMENT[kind];
  return h('p', { class: `ct-needs__settle ct-needs__settle--${mark}` }, icon(glyph), h('span', null, words));
}

/** `open` handles the panel's rows; on the website each row is a link to `hrefFor(postId)`. */
function voteRows(votes: VoteList['votes'], open: ((postId: string) => void) | null, hrefFor?: (postId: string) => string) {
  return h(
    'ul',
    { class: 'ct-needs ct-needs--links ct-needs--votes' },
    ...votes.map((v) => {
      const d = day(v.cast_at);
      return h(
        'li',
        { class: 'ct-needs__row' },
        h('p', { class: 'ct-needs__text' }, h('a', { class: 'ct-needs__link', href: hrefFor?.(v.post_id) ?? '#', onclick: open ? (e: Event) => (e.preventDefault(), open(v.post_id)) : null }, ...rowText(v))),
        h('p', { class: 'ct-needs__you' }, `You voted ${v.vote === 'real' ? 'Real' : 'Fake'} on `, h('time', { class: 'ct-nowrap', datetime: d.iso }, d.text), '.'),
        rowScore(v),
        settlementLine(v.settlement),
      );
    }),
  );
}

/** Your votes (19c, 26), or one sentence before the first vote (19c3, 26c). `lead` is the class of the line at the top. */
export function yourVotes(votes: VoteList['votes'], lead: string, open: ((postId: string) => void) | null, hrefFor?: (postId: string) => string): HTMLElement[] {
  const quiet = h('p', { class: 'ct-quiet-line' }, 'Only you see this list.');
  if (!votes.length) return [h('p', { class: lead }, 'You haven’t voted on a post yet. Posts you vote on appear here, ', h('span', { class: 'ct-nowrap' }, 'newest first.')), quiet];
  return [h('p', { class: lead }, 'Posts you voted on, newest first.'), voteRows(votes, open, hrefFor), quiet];
}
