// Where the links in sign-in's emails land. From 14h: 28 Choose a new password, 28b Password saved, 28c Link no longer
// works. From 14d (mode=verifyEmail): 29 Email verified, 29b Verification link no longer works.
import { AuthError } from '@shared/auth/port';
import { h, type Child } from '@shared/ui/h';
import { icon } from '@shared/ui/icons';
import { auth, startSite } from '../site';

const flow = startSite('home');
const params = new URLSearchParams(location.search);
const code = params.get('oobCode') ?? '';
const NOTE = 'ct-page__col ct-page__col--form ct-webnote';

/** The page's main, a child of body as the header and the footer are (Pass 7.8: a page fills its window). */
const page = (cls: string, article: Child[], ...rest: Child[]) =>
  document.querySelector('body > main')!.replaceWith(h('main', { class: 'ct-page' }, h('div', { class: cls }, h('div', { class: 'ct-article' }, ...article), ...rest)));
const title = (text: string) => h('h1', null, text);
const lead = (...text: Child[]) => h('p', { class: 'ct-article__lead' }, ...text);
const button = (text: string, onClick: () => void) => h('a', { class: 'ct-button ct-button--primary', href: '#', onclick: (e: Event) => (e.preventDefault(), onClick()) }, text);

const expired = () => page(NOTE, [title('This link no longer works'), lead('It may have expired, or been used already. Ask for a new one.')], button('Get a new link', () => flow.resetPassword()));
const saved = () => page(NOTE, [title('Password saved'), lead('Sign in with your new password, here or in the extension.')], button('Sign in', () => flow.signInWithEmail()));

/**
 * 29. Its clause about a waiting vote (“…choose I’ve verified it: your vote for Real will count.”) needs the vote that
 * waits in the side panel, which the website can't know and the link doesn't carry, so it is left out and the sentence
 * reads without it, as any detail the client doesn't know is (system design, table 4.5). No button: the next step is in
 * the side panel.
 */
const verified = (email: string) =>
  page(NOTE, [title('Email verified'), lead(email ? h('b', null, email) : 'Your email', ' is verified.'), h('p', null, 'Open the side panel and choose I’ve verified it. You can close this tab.')]);

/** 29b: the link expired, or was used already (also a link opened twice). */
const verifyExpired = () =>
  page(NOTE, [
    title('This link no longer works'),
    lead('It may have expired, or been used already.'),
    h('p', null, 'If your email is already verified, there is nothing more to do. Otherwise open the side panel, under Verify your email, and choose Resend the link.'),
  ]);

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
  page('ct-page__col ct-page__col--form', [title('Choose a new password'), lead('For ', h('b', null, email))], formEl);
}

if (params.get('mode') === 'verifyEmail') {
  try {
    verified(await auth.verifyEmail(code));
  } catch {
    verifyExpired();
  }
} else {
  try {
    form(await auth.checkResetLink(code), null);
  } catch {
    expired();
  }
}
document.documentElement.dataset.loaded = 'true';
