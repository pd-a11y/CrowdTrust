// 28 Choose a new password, 28b Password saved, 28c Link no longer works: where the link from 14h lands.
import { AuthError } from '@shared/auth/port';
import { h, type Child } from '@shared/ui/h';
import { icon } from '@shared/ui/icons';
import { auth, startSite } from '../site';

const flow = startSite('home');
const params = new URLSearchParams(location.search);
const code = params.get('oobCode') ?? '';
const app = () => document.querySelector('#app, main.ct-page')!;

const page = (cls: string, title: string, lead: Child | Child[], ...rest: Child[]) =>
  app().replaceWith(
    h('main', { class: 'ct-page' }, h('div', { class: cls }, h('div', { class: 'ct-article' }, h('h1', null, title), h('p', { class: 'ct-article__lead' }, ...(Array.isArray(lead) ? lead : [lead]))), ...rest)),
  );

const note = (title: string, lead: string, button: string, onClick: () => void) =>
  page('ct-page__col ct-page__col--form ct-webnote', title, lead, h('a', { class: 'ct-button ct-button--primary', href: '#', onclick: (e: Event) => (e.preventDefault(), onClick()) }, button));

const expired = () => note('This link no longer works', 'It may have expired, or been used already. Ask for a new one.', 'Get a new link', () => flow.resetPassword());
const saved = () => note('Password saved', 'Sign in with your new password, here or in the extension.', 'Sign in', () => flow.signInWithEmail());

function form(email: string, error: string | null) {
  const password = h('input', {
    class: 'ct-field__input',
    id: 'password',
    name: 'password',
    type: 'password',
    autocomplete: 'new-password',
    'aria-describedby': 'password-hint',
  });
  const formEl = h(
    'form',
    { class: 'ct-webform' },
    h('input', { type: 'email', name: 'username', value: email, autocomplete: 'username', 'aria-label': 'Email', hidden: true }),
    h('div', { class: 'ct-field' }, h('label', { class: 'ct-field__label', for: 'password' }, 'New password'), password, h('p', { class: 'ct-field__hint', id: 'password-hint' }, 'At least 8 characters.')),
    error && h('p', { class: 'ct-alert', role: 'alert' }, icon('info-fill'), h('span', null, error)),
    h('button', { class: 'ct-button ct-button--primary', type: 'submit' }, 'Save password'),
  );
  formEl.addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await auth.confirmPasswordReset(code, password.value);
      saved();
    } catch (err) {
      if (err instanceof AuthError && err.code === 'weak_password') form(email, 'Use at least 8 characters.');
      else expired();
    }
  });
  page('ct-page__col ct-page__col--form', 'Choose a new password', ['For ', h('b', null, email)], formEl);
}

if (params.get('mode') === 'verifyEmail') {
  try {
    await auth.verifyEmail(code);
    page('ct-page__col ct-page__col--form ct-webnote', 'Email verified', 'Go back to CrowdTrust and choose I’ve verified it.');
  } catch {
    expired();
  }
} else {
  try {
    form(await auth.checkResetLink(code), null);
  } catch {
    expired();
  }
}
document.documentElement.dataset.loaded = 'true';
