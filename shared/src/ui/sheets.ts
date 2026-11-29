// Sheets as native dialogs (package README, Accessibility): 14–14h, 19b, 25–25e; on the website 26b, 27, 27b and Report a problem.
import type { Vote } from '../api/types';
import type { AuthErrorCode } from '../auth/port';
import { NOTE_MAX, type Problem, type ProblemReport } from '../feedback';
import { h, type Child } from './h';
import { icon } from './icons';
import { backButton, iconButton } from './parts';

export type Sheet =
  | { kind: 'vote_sign_in'; vote: Vote }
  | { kind: 'choose'; from: 'menu' | 'page' }
  /** Over a result the Menu starts with Check another post and ends with Report a problem (FR-CL-8). */
  | { kind: 'menu'; email: string | null; overResult: boolean }
  | { kind: 'privacy'; next: 'google' | 'email' | 'vote' }
  | { kind: 'sign_up'; email: string; error: AuthErrorCode | null }
  | { kind: 'sign_in'; email: string; error: AuthErrorCode | null }
  | { kind: 'reset'; email: string; error: AuthErrorCode | null }
  | { kind: 'reset_sent'; email: string }
  | { kind: 'verify'; email: string; vote: Vote | null; notYet: boolean }
  | { kind: 'failed'; vote: Vote | null }
  | { kind: 'delete' }
  /** 25d: the fact-check choice shows only when the result shows a fact-check, applied or related. */
  | { kind: 'report'; factCheck: boolean; error: 'failed' | null }
  | { kind: 'report_sent' };

export interface SheetHandlers {
  close(): void;
  back(): void;
  google(): void;
  email(): void;
  agree(): void;
  signIn(): void;
  signUp(): void;
  forgot(): void;
  account(): void;
  submit(fields: { email: string; password: string }): void;
  resendReset(): void;
  verified(): void;
  resend(): void;
  differentEmail(): void;
  confirmDelete(): void;
  newCheck(): void;
  report(): void;
  sendReport(report: ProblemReport): void;
}

export interface SheetLinks {
  howItWorks: string;
  /** The privacy policy (30). */
  privacy: string;
  /**
   * Where the privacy policy opens: the panel opens the website's page in a new tab (14b, 25); the website opens its own
   * page in the same tab (27c). The default is the panel's.
   */
  privacyOpens?: 'new_tab' | 'same_tab';
}

const voteWord = (v: Vote) => (v === 'real' ? 'Real' : 'Fake');

const ERRORS: Record<AuthErrorCode, string> = {
  cancelled: 'Sign-in was cancelled.',
  failed: 'Couldn’t sign you in. Try again.',
  email_in_use: 'An account with this email already exists. Sign in instead.',
  weak_password: 'Use at least 8 characters.',
  wrong_password: 'The email or password is wrong.',
  invalid_email: 'Check the email address.',
  link_expired: 'This link no longer works.',
};

/** The choices of Report a problem, in order; `id` is what the markup carries, `option` what the API keeps (v1.5). */
const PROBLEMS: { id: string; option: Problem; text: string }[] = [
  { id: 'factcheck', option: 'different_claim', text: 'The fact-check is about a different claim' },
  { id: 'link', option: 'broken_link', text: 'A link doesn’t work' },
  { id: 'other', option: 'other', text: 'Something else' },
];

const prevent = (fn: () => void) => (e: Event) => {
  e.preventDefault();
  fn();
};

const action = (text: string, onClick: () => void, cls = 'ct-link') => h('a', { class: cls, href: '#', onclick: prevent(onClick) }, text);
const primary = (text: string, onClick: () => void) => h('button', { class: 'ct-button ct-button--primary ct-button--block', type: 'button', onclick: prevent(onClick) }, text);
const secondary = (text: string, onClick: () => void) => h('button', { class: 'ct-button ct-button--block', type: 'button', onclick: prevent(onClick) }, text);
const newTab = (text: string, href: string, cls: string) =>
  h('a', { class: cls, href, target: '_blank', rel: 'noopener' }, text, h('span', { class: 'ct-sr' }, ', opens in a new tab'));

function field(name: 'email' | 'password', label: string, value: string, autocomplete: string, hint?: string) {
  const input = h('input', {
    class: 'ct-field__input',
    id: name,
    name,
    type: name,
    autocomplete,
    'aria-describedby': hint ? `${name}-hint` : null,
  });
  if (value) input.defaultValue = value;
  return h('div', { class: 'ct-field' }, h('label', { class: 'ct-field__label', for: name }, label), input, hint && h('p', { class: 'ct-field__hint', id: `${name}-hint` }, hint));
}

const alertLine = (text: string | null) => text && h('p', { class: 'ct-alert', role: 'alert' }, icon('info-fill'), h('span', null, text));
const errorLine = (code: AuthErrorCode | null) => alertLine(code && ERRORS[code]);

export function renderSheet(sheet: Sheet, on: SheetHandlers, links: SheetLinks, titleId = 'sheet-title'): HTMLDialogElement {
  const privacy = (text: string, cls: string) => (links.privacyOpens === 'same_tab' ? h('a', { class: cls, href: links.privacy }, text) : newTab(text, links.privacy, cls));
  const dialog = (title: string, head: 'close' | 'back', ...body: Child[]) => {
    const titleEl = h('h2', { class: 'ct-sheet__title', id: titleId }, title);
    const headEl =
      head === 'close'
        ? h('div', { class: 'ct-sheet__head' }, titleEl, iconButton('Close', 'close', prevent(on.close), 'end'))
        : h('div', { class: 'ct-sheet__head' }, backButton(prevent(on.back)), titleEl);
    return h('dialog', { class: 'ct-sheet', 'aria-labelledby': titleId }, headEl, ...body);
  };

  /** Everything under the head is one form, so Enter submits and password managers see the fields. */
  const formDialog = (title: string, head: 'close' | 'back', ...body: Child[]) => {
    const form = h('form', null, ...body);
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      const value = (n: string) => (form.querySelector<HTMLInputElement>(`[name="${n}"]`)?.value ?? '').trim();
      on.submit({ email: value('email'), password: form.querySelector<HTMLInputElement>('[name="password"]')?.value ?? '' });
    });
    return dialog(title, head, form);
  };
  const submit = (text: string) => h('button', { class: 'ct-button ct-button--primary ct-button--block', type: 'submit' }, text);

  switch (sheet.kind) {
    case 'vote_sign_in':
      return dialog(
        'Sign in to vote',
        'close',
        h('p', { class: 'ct-sheet__text' }, `You chose ${voteWord(sheet.vote)}. It counts once you’re signed in.`),
        primary('Continue with Google', on.google),
        secondary('Use email', on.email),
      );
    case 'choose':
      return dialog(
        'Sign in',
        sheet.from === 'menu' ? 'back' : 'close',
        h('p', { class: 'ct-sheet__text' }, 'Signing in is only needed to vote.'),
        primary('Continue with Google', on.google),
        secondary('Use email', on.email),
      );
    case 'menu':
      return dialog(
        'Menu',
        'close',
        sheet.email && h('p', { class: 'ct-sheet__meta' }, `Signed in as ${sheet.email}`),
        h(
          'ul',
          { class: 'ct-menu' },
          sheet.overResult && h('li', null, action('Check another post', on.newCheck, 'ct-menu__item')),
          h('li', null, sheet.email ? action('Account', on.account, 'ct-menu__item') : action('Sign in', on.signIn, 'ct-menu__item')),
          h('li', null, newTab('How it works', links.howItWorks, 'ct-menu__item')),
          h('li', null, privacy('Privacy', 'ct-menu__item')),
          sheet.overResult && h('li', null, action('Report a problem', on.report, 'ct-menu__item')),
        ),
      );
    case 'privacy':
      return dialog(
        'Before you sign up',
        'close',
        h('p', { class: 'ct-sheet__text' }, 'CrowdTrust keeps:'),
        h(
          'ul',
          { class: 'ct-sheet__list' },
          h('li', null, 'Your email address'),
          h('li', null, 'Your name and profile photo from Google, if you sign in with Google'),
          h('li', null, 'Your votes, never shown with your name'),
          h('li', null, 'Your IP address, for 30 days, to limit abuse'),
        ),
        // Where the data is stored (system design 4.1.7; Pass 7.8.1).
        h('p', { class: 'ct-sheet__meta' }, 'Sign-in is run by Google in the United States. Everything else is stored in Singapore.'),
        h('p', { class: 'ct-sheet__meta' }, 'Votes are weighted by how often they match later ', h('span', { class: 'ct-nowrap' }, 'fact-checks.'), ' If you delete your account, your votes stay, no longer linked to you.'),
        h('p', { class: 'ct-sheet__link' }, privacy('Read the privacy policy', 'ct-link')),
        primary('Agree and continue', on.agree),
        secondary('Not now', on.close),
      );
    case 'sign_up':
      return formDialog(
        'Create an account',
        'back',
        field('email', 'Email', sheet.email, 'email'),
        field('password', 'Password', '', 'new-password', 'At least 8 characters.'),
        errorLine(sheet.error),
        submit('Create account'),
        h('p', { class: 'ct-sheet__center' }, 'Already have an account? ', action('Sign in', on.signIn)),
      );
    case 'sign_in':
      return formDialog(
        'Sign in',
        'back',
        field('email', 'Email', sheet.email, 'email'),
        field('password', 'Password', '', 'current-password'),
        h('p', { class: 'ct-field__link' }, action('Forgot password?', on.forgot)),
        errorLine(sheet.error),
        submit('Sign in'),
        h('p', { class: 'ct-sheet__center' }, 'New to CrowdTrust? ', action('Create an account', on.signUp)),
      );
    case 'reset':
      return formDialog(
        'Reset your password',
        'back',
        h('p', { class: 'ct-sheet__text' }, 'A link to choose a new password will be sent to this email.'),
        field('email', 'Email', sheet.email, 'email'),
        errorLine(sheet.error),
        submit('Send link'),
      );
    case 'reset_sent':
      return dialog(
        'Check your email',
        'close',
        h('p', { class: 'ct-sheet__text' }, 'If an account uses ', h('b', null, sheet.email), ', a link to choose a new password is on its way.'),
        h('p', { class: 'ct-sheet__meta' }, 'Open it on any device, then sign in here with your new password.'),
        action('Back to sign in', on.signIn, 'ct-button ct-button--primary ct-button--block'),
        h('p', { class: 'ct-sheet__links' }, action('Resend the link', on.resendReset), action('Use a different email', on.forgot)),
      );
    case 'verify':
      return dialog(
        'Verify your email',
        'close',
        h('p', { class: 'ct-sheet__text' }, 'Open the link sent to ', h('b', null, sheet.email), ', then come back here.'),
        sheet.notYet
          ? h('p', { class: 'ct-sheet__meta', role: 'alert' }, 'Not verified yet. Open the link in the email first.')
          : h('p', { class: 'ct-sheet__meta' }, sheet.vote ? `Your vote for ${voteWord(sheet.vote)} counts once your email is verified.` : 'Signed-in votes count once your email is verified.'),
        primary('I’ve verified it', on.verified),
        h('p', { class: 'ct-sheet__links' }, action('Resend the link', on.resend), action('Use a different email', on.differentEmail)),
      );
    case 'failed':
      return dialog(
        'Couldn’t sign you in',
        'close',
        h('p', { class: 'ct-sheet__text' }, 'Google couldn’t be reached. Check your connection and try again.'),
        sheet.vote && h('p', { class: 'ct-sheet__meta' }, `Your vote for ${voteWord(sheet.vote)} hasn’t been sent.`),
        primary('Try again', on.google),
        secondary('Use email', on.email),
      );
    case 'delete':
      return dialog(
        'Delete your account?',
        'close',
        h('p', { class: 'ct-sheet__text' }, 'Your votes stay in the totals, no longer linked to you.'),
        h('p', { class: 'ct-sheet__text' }, 'You can’t undo this.'),
        h('button', { class: 'ct-button ct-button--ink ct-button--block', type: 'button', onclick: prevent(on.confirmDelete) }, 'Delete account'),
        secondary('Cancel', on.close),
      );
    case 'report': {
      const choices = PROBLEMS.filter((p) => sheet.factCheck || p.option !== 'different_claim');
      const form = h(
        'form',
        { class: 'ct-report' },
        h(
          'fieldset',
          { class: 'ct-choices' },
          h('legend', { class: 'ct-choices__legend' }, 'What’s wrong with this result?'),
          ...choices.map((p, i) =>
            h(
              'label',
              { class: 'ct-choice', for: `problem-${p.id}` },
              h('input', { class: 'ct-choice__input', type: 'radio', id: `problem-${p.id}`, name: 'problem', value: p.id, checked: i === 0 }),
              h('span', { class: 'ct-choice__mark', 'aria-hidden': 'true' }),
              h('span', null, p.text),
            ),
          ),
        ),
        h('div', { class: 'ct-field' }, h('label', { class: 'ct-field__label', for: 'report-details' }, 'Details (optional)'), h('textarea', { class: 'ct-field__input ct-field__input--area', id: 'report-details', name: 'details', maxlength: String(NOTE_MAX) })),
        alertLine(sheet.error && 'Couldn’t send the report. Try again.'),
        h('p', { class: 'ct-sheet__meta' }, 'Reports go to the CrowdTrust team. They don’t change the score.'),
        submit('Send report'),
      );
      form.addEventListener('submit', (e) => {
        e.preventDefault();
        const chosen = form.querySelector<HTMLInputElement>('input[name="problem"]:checked')?.value;
        on.sendReport({
          option: PROBLEMS.find((p) => p.id === chosen)?.option ?? 'other',
          note: (form.querySelector<HTMLTextAreaElement>('[name="details"]')?.value ?? '').trim(),
        });
      });
      return dialog('Report a problem', 'close', form);
    }
    case 'report_sent':
      return dialog('Report sent', 'close', h('p', { class: 'ct-sheet__text' }, 'The CrowdTrust team will look into it.'), secondary('Done', on.close));
  }
}

/** Opens a sheet modally; Tab wraps inside it, the arrow keys move through the Menu, and Escape calls `onDismiss`. */
export function openSheet(container: Element, sheet: HTMLDialogElement, onDismiss: () => void): HTMLDialogElement {
  container.append(sheet);
  sheet.addEventListener('cancel', (e) => {
    e.preventDefault();
    onDismiss();
  });
  sheet.addEventListener('keydown', (e) => {
    if (moveInMenu(sheet, e)) return;
    if (e.key !== 'Tab') return;
    const items = Array.from(sheet.querySelectorAll<HTMLElement>('a[href], button:not([hidden]), input, textarea'));
    const first = items[0];
    const last = items.at(-1);
    if (!first || !last) return;
    const at = document.activeElement;
    if (e.shiftKey ? at === first || !sheet.contains(at) : at === last) {
      e.preventDefault();
      (e.shiftKey ? last : first).focus();
    }
  });
  sheet.showModal();
  return sheet;
}

/** In the Menu, ArrowDown and ArrowUp move through the rows and wrap; Home and End go to the first and last. */
function moveInMenu(sheet: HTMLDialogElement, e: KeyboardEvent): boolean {
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return false;
  const rows = Array.from(sheet.querySelectorAll<HTMLElement>('.ct-menu__item'));
  if (!rows.length) return false;
  const at = rows.indexOf(document.activeElement as HTMLElement);
  const next = e.key === 'Home' ? 0 : e.key === 'End' ? rows.length - 1 : e.key === 'ArrowDown' ? (at + 1) % rows.length : (at <= 0 ? rows.length : at) - 1;
  e.preventDefault();
  rows[next]?.focus();
  return true;
}
