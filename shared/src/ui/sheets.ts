// Sheets 14–14e and 19b as native dialogs (package README, Accessibility).
import type { Vote } from '../api/types';
import type { AuthErrorCode } from '../auth/port';
import { h, type Child } from './h';
import { icon } from './icons';
import { iconButton, link } from './parts';

export type Sheet =
  | { kind: 'sign_in'; vote: Vote | null }
  | { kind: 'privacy'; next: 'google' | 'email' }
  | { kind: 'email'; mode: 'sign_up' | 'sign_in'; email: string; error: AuthErrorCode | null }
  | { kind: 'verify'; email: string; vote: Vote | null; notYet: boolean }
  | { kind: 'failed'; vote: Vote | null }
  | { kind: 'delete' };

export interface SheetHandlers {
  close(): void;
  google(): void;
  email(): void;
  agree(): void;
  submitEmail(email: string, password: string): void;
  switchEmailMode(): void;
  verified(): void;
  resend(): void;
  differentEmail(): void;
  confirmDelete(): void;
}

const voteWord = (v: Vote) => (v === 'real' ? 'Real' : 'Fake');

const ERRORS: Record<AuthErrorCode, string> = {
  cancelled: 'Sign-in was cancelled.',
  failed: 'Couldn’t sign you in. Try again.',
  email_in_use: 'An account with this email already exists. Sign in instead.',
  weak_password: 'Use at least 8 characters.',
  wrong_password: 'The email or password is wrong.',
  invalid_email: 'Check the email address.',
};

const prevent = (fn: () => void) => (e: Event) => {
  e.preventDefault();
  fn();
};

function dialog(title: string, head: 'close' | 'back', on: SheetHandlers, ...body: Child[]) {
  const titleEl = h('h2', { class: 'ct-sheet__title', id: 'sheet-title' }, title);
  const headEl =
    head === 'close'
      ? h('div', { class: 'ct-sheet__head' }, titleEl, iconButton('Close', 'close', prevent(on.close)))
      : h('div', { class: 'ct-sheet__head' }, h('a', { class: 'ct-iconbutton', href: '#', 'aria-label': 'Back', onclick: prevent(on.close) }, icon('arrow_back')), titleEl);
  return h('dialog', { class: 'ct-sheet', 'aria-labelledby': 'sheet-title' }, headEl, ...body);
}

const primary = (text: string, onClick: () => void) => h('button', { class: 'ct-button ct-button--primary ct-button--block', type: 'button', onclick: prevent(onClick) }, text);
const secondary = (text: string, onClick: () => void) => h('button', { class: 'ct-button ct-button--block', type: 'button', onclick: prevent(onClick) }, text);

export function renderSheet(sheet: Sheet, on: SheetHandlers, privacyUrl: string): HTMLDialogElement {
  switch (sheet.kind) {
    case 'sign_in':
      return dialog(
        'Sign in to vote',
        'close',
        on,
        sheet.vote && h('p', { class: 'ct-sheet__text' }, `You chose ${voteWord(sheet.vote)}. It counts once you’re signed in.`),
        primary('Continue with Google', on.google),
        secondary('Use email', on.email),
      );
    case 'privacy':
      return dialog(
        'Before you sign up',
        'close',
        on,
        h('p', { class: 'ct-sheet__text' }, 'CrowdTrust keeps:'),
        h(
          'ul',
          { class: 'ct-sheet__list' },
          h('li', null, 'Your email address'),
          h('li', null, 'Your name and profile photo from Google, if you sign in with Google'),
          h('li', null, 'Your votes, never shown with your name'),
          h('li', null, 'Your IP address, for 30 days, to limit abuse'),
        ),
        h('p', { class: 'ct-sheet__meta' }, 'Votes are weighted by how often they match later ', h('span', { class: 'ct-nowrap' }, 'fact-checks.'), ' If you delete your account, your votes stay, no longer linked to you.'),
        h('p', { class: 'ct-sheet__link' }, link('Read the privacy policy', privacyUrl)),
        primary('Agree and continue', on.agree),
        secondary('Not now', on.close),
      );
    case 'email': {
      const signUp = sheet.mode === 'sign_up';
      const email = h('input', { class: 'ct-field__input', id: 'email', name: 'email', type: 'email', autocomplete: 'email' });
      email.defaultValue = sheet.email;
      const password = h('input', {
        class: 'ct-field__input',
        id: 'password',
        name: 'password',
        type: 'password',
        autocomplete: signUp ? 'new-password' : 'current-password',
        'aria-describedby': signUp ? 'password-hint' : null,
      });
      const form = h(
        'form',
        null,
        h('div', { class: 'ct-field' }, h('label', { class: 'ct-field__label', for: 'email' }, 'Email'), email),
        h('div', { class: 'ct-field' }, h('label', { class: 'ct-field__label', for: 'password' }, 'Password'), password, signUp && h('p', { class: 'ct-field__hint', id: 'password-hint' }, 'At least 8 characters.')),
        sheet.error && h('p', { class: 'ct-alert', role: 'alert' }, icon('info-fill'), h('span', null, ERRORS[sheet.error])),
        h('button', { class: 'ct-button ct-button--primary ct-button--block', type: 'submit' }, signUp ? 'Create account' : 'Sign in'),
      );
      form.addEventListener('submit', (e) => {
        e.preventDefault();
        on.submitEmail(email.value.trim(), password.value);
      });
      return dialog(
        signUp ? 'Create an account' : 'Sign in',
        'back',
        on,
        form,
        h('p', { class: 'ct-sheet__center' }, signUp ? 'Already have an account? ' : 'New here? ', h('a', { class: 'ct-link', href: '#', onclick: prevent(on.switchEmailMode) }, signUp ? 'Sign in' : 'Create an account')),
      );
    }
    case 'verify':
      return dialog(
        'Verify your email',
        'close',
        on,
        h('p', { class: 'ct-sheet__text' }, 'Open the link sent to ', h('b', null, sheet.email), ', then come back here.'),
        sheet.notYet ? h('p', { class: 'ct-sheet__meta', role: 'alert' }, 'Not verified yet. Open the link in the email first.') : sheet.vote && h('p', { class: 'ct-sheet__meta' }, `Your vote for ${voteWord(sheet.vote)} counts once your email is verified.`),
        primary('I’ve verified it', on.verified),
        h('p', { class: 'ct-sheet__links' }, h('a', { class: 'ct-link', href: '#', onclick: prevent(on.resend) }, 'Resend the link'), h('a', { class: 'ct-link', href: '#', onclick: prevent(on.differentEmail) }, 'Use a different email')),
      );
    case 'failed':
      return dialog(
        'Couldn’t sign you in',
        'close',
        on,
        h('p', { class: 'ct-sheet__text' }, 'Google couldn’t be reached. Check your connection and try again.'),
        sheet.vote && h('p', { class: 'ct-sheet__meta' }, `Your vote for ${voteWord(sheet.vote)} hasn’t been sent.`),
        primary('Try again', on.google),
        secondary('Use email', on.email),
      );
    case 'delete':
      return dialog(
        'Delete your account?',
        'close',
        on,
        h('p', { class: 'ct-sheet__text' }, 'Your votes stay in the totals, no longer linked to you.'),
        h('p', { class: 'ct-sheet__text' }, 'You can’t undo this.'),
        h('button', { class: 'ct-button ct-button--ink ct-button--block', type: 'button', onclick: prevent(on.confirmDelete) }, 'Delete account'),
        secondary('Cancel', on.close),
      );
  }
}

/** Opens a sheet modally; Tab wraps inside it and Escape calls `onDismiss`. */
export function openSheet(container: Element, sheet: HTMLDialogElement, onDismiss: () => void): HTMLDialogElement {
  container.append(sheet);
  sheet.addEventListener('cancel', (e) => {
    e.preventDefault();
    onDismiss();
  });
  sheet.addEventListener('keydown', (e) => {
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
