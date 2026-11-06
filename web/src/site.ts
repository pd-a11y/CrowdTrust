// Shared by every website page: styles, header, sign-in, the vote flow and where feedback goes.
import '@ui/tokens.css';
import '@ui/components.css';
import '@ui/js/ct.js';
import '@shared/styles/fixes.css';
import { createApi } from '@shared/api/client';
import { VoteFlow, type FlowView } from '@shared/auth/flow';
import type { Sheet } from '@shared/ui/sheets';
import type { AuthPort, AuthUser } from '@shared/auth/port';
import { config } from '@shared/config';
import { apiFeedback, webStorage } from '@shared/feedback';
import { h, s } from '@shared/ui/h';
import { icon } from '@shared/ui/icons';
import { tip } from '@shared/ui/parts';

export const auth: AuthPort =
  import.meta.env.VITE_AUTH_MODE === 'fake'
    ? (await import('@shared/auth/fake')).fakeAuth({ storage: sessionStorage })
    : (await import('./auth/firebase')).webAuth();

export const api = createApi({ baseUrl: config.apiBaseUrl, token: () => auth.token() });

/** Was this explanation helpful? and Report a problem go to the API; the reader's own answer stays in this browser (shared/src/feedback.ts). */
export const feedback = apiFeedback(api, webStorage(localStorage));

/** The home page hands its input to the result page. */
export const PENDING = 'ct:check';

export const links = { howItWorks: 'how-it-works.html', weighting: 'how-it-works.html#evidence', privacy: 'how-it-works.html#data' };

const consent = {
  get: async () => localStorage.getItem('ct:privacy-agreed') === 'true',
  set: async () => localStorage.setItem('ct:privacy-agreed', 'true'),
};

function lockup() {
  const bar = (x: string, y: string, w: string, hgt: string, rx: string) => s('rect', { x, y, width: w, height: hgt, rx });
  return h(
    'a',
    { class: 'ct-lockup', href: './', 'aria-label': 'CrowdTrust home' },
    s(
      'svg',
      { viewBox: '0 0 128 128', width: '28', height: '28', 'aria-hidden': 'true', focusable: 'false' },
      s('rect', { width: '128', height: '128', rx: '28', fill: '#f2b705' }),
      s(
        'g',
        { transform: 'translate(16 12) scale(3)' },
        s(
          'g',
          { fill: '#15181c' },
          bar('2.5', '20.5', '27', '2.8', '1.4'),
          bar('2.95', '16.4', '1.1', '3.6', '.55'),
          bar('9.20', '18', '1.1', '2', '.55'),
          bar('15.45', '16.4', '1.1', '3.6', '.55'),
          bar('27.95', '18', '1.1', '2', '.55'),
          s('path', { d: 'M16.3 7.5h10.4a1.2 1.2 0 0 1 1 1.8l-5.2 9.4a1.2 1.2 0 0 1-2.1 0l-5.2-9.4a1.2 1.2 0 0 1 1.1-1.8z' }),
        ),
      ),
    ),
    h('span', { class: 'ct-lockup__word', 'aria-hidden': 'true' }, 'CrowdTrust'),
  );
}

export type PageName = 'home' | 'result' | 'how' | 'account' | 'needs';

function header(user: AuthUser | null, page: PageName, signIn: () => void) {
  const current = (name: PageName) => (page === name ? 'page' : null);
  if (!user?.emailVerified) {
    return h(
      'header',
      { class: 'ct-site' },
      lockup(),
      h('nav', { class: 'ct-site__nav', 'aria-label': 'Main' }, h('a', { href: 'how-it-works.html', 'aria-current': current('how') }, 'How it works'), h('a', { href: '#', onclick: (e: Event) => (e.preventDefault(), signIn()) }, 'Sign in')),
    );
  }
  return h(
    'header',
    { class: 'ct-site ct-site--signed-in' },
    lockup(),
    h('nav', { class: 'ct-site__nav', 'aria-label': 'Main' }, h('a', { href: 'how-it-works.html', 'aria-current': current('how') }, 'How it works'), h('a', { href: 'needs-votes.html', 'aria-current': current('needs') }, 'Needs votes')),
    h('a', { class: 'ct-iconbutton ct-site__account', href: 'account.html', 'aria-label': 'Account', 'aria-current': current('account') }, icon('account_circle'), tip('Account', 'end')),
  );
}

/** Navigation stands in for the panel's sub-pages. A getter in `view` (the result page's `currentResult`) stays a getter. */
export function pageView(view: Partial<FlowView> = {}): FlowView {
  const base: FlowView = {
    root: document.body,
    currentResult: null,
    update: () => {},
    showAccount: () => location.assign('account.html'),
    showVotes: () => location.assign('account.html'),
    leaveAccount: () => location.assign('./'),
    newCheck: () => location.assign('./'),
  };
  return Object.defineProperties(base, Object.getOwnPropertyDescriptors(view));
}

/** 26b, 27 and 27b name their dialogs by their own ids. */
const titleId = (sheet: Sheet) =>
  sheet.kind === 'delete' ? 'delete-title' : sheet.kind === 'choose' || sheet.kind === 'sign_in' ? 'signin-title' : 'sheet-title';

export function startSite(page: PageName, view: FlowView = pageView()) {
  const flow = new VoteFlow({ panel: view, api, auth, consent, feedback, links: { howItWorks: links.howItWorks, privacy: links.privacy }, titleId });
  const draw = () => document.querySelector('header.ct-site')?.replaceWith(header(auth.current(), page, () => flow.signIn()));
  draw();
  auth.onChange(draw);
  document.documentElement.dataset.ready = 'true';
  return flow;
}
