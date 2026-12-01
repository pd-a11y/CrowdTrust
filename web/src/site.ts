// Shared by every website page: styles, header, sign-in, the vote flow and where feedback goes.
import '@ui/tokens.css';
import '@ui/components.css';
import '@ui/js/ct.js';
import '@shared/styles/fixes.css';
import { createApi } from '@shared/api/client';
import type { PostId, Result } from '@shared/api/types';
import type { FakeOptions } from '@shared/auth/fake';
import { VoteFlow, type FlowView } from '@shared/auth/flow';
import { startAuth, type AuthPort, type AuthUser } from '@shared/auth/port';
import { config } from '@shared/config';
import { apiFeedback, webStorage } from '@shared/feedback';
import { h, s } from '@shared/ui/h';
import { icon } from '@shared/ui/icons';
import { tip } from '@shared/ui/parts';
import { reloadOnReturn } from './auth/google';
import { heldVote } from './auth/held';
import { watchKeyboard } from './keyboard';
import { dialogTitleId } from './view';

// No form on the website is sent by the browser: each page's script handles its own. Set before the sign-in module
// loads, so a press of Check or Enter in that moment does nothing, rather than reload the page with the text in its address.
addEventListener('submit', (e) => e.preventDefault(), { capture: true });
watchKeyboard();

// Firebase has the sign-in state a moment after the start: nothing here waits for it. The two pages for a signed-in
// reader wait for it before their gate (account, Needs votes), and the flow reads the open result again with the token
// once it is known. A start that throws leaves the site working, signed out.
export const auth: AuthPort = await startAuth(async () =>
  import.meta.env.VITE_AUTH_MODE === 'fake' ? (await import('@shared/auth/fake')).fakeAuth(fakeOptions()) : (await import('./auth/firebase')).webAuth(),
);

/**
 * The fake sign-in's options: the user is kept across page loads. In tests only, `ct:fake-late` delays the state as
 * Firebase's arrives and `ct:fake-broken` makes the start throw (tests/sign-in-state.spec.ts); `ct:fake-google` picks how
 * Google answers, `ct:fake-redirected` what a full-page sign-in comes back with, and `ct:fake-stays` keeps the page that
 * left, as the browser's cache does (tests/redirect-sign-in.spec.ts).
 */
function fakeOptions(): FakeOptions {
  if (import.meta.env.MODE !== 'test') return { storage: sessionStorage };
  return {
    storage: sessionStorage,
    late: Number(sessionStorage.getItem('ct:fake-late')) || undefined,
    broken: sessionStorage.getItem('ct:fake-broken') !== null,
    google: (sessionStorage.getItem('ct:fake-google') as FakeOptions['google'] | null) ?? 'ok',
    redirected: (sessionStorage.getItem('ct:fake-redirected') as FakeOptions['redirected'] | null) ?? 'ok',
    reload: sessionStorage.getItem('ct:fake-stays') === null ? undefined : () => {},
  };
}

// The website's version is the commit it was built from (system design 4.1.3). It has no recognition, only the paste box,
// so it reports no recognition failures.
export const api = createApi({ baseUrl: config.apiBaseUrl, token: () => auth.token(), clientVersion: `web-${config.buildCommit}` });

/** Was this explanation helpful? and Report a problem go to the API; the reader's own answer stays in this browser (shared/src/feedback.ts). */
export const feedback = apiFeedback(api, webStorage(localStorage));

/** 22b's Check this post goes to the home with the post's link, and the home checks it there (21c). */
export const PENDING = 'ct:check';

/** The home hands the result of its check to the result page, which shows it at once; a reload or a shared link reads the post. */
const HANDED = 'ct:result';

export const resultUrl = (postId: PostId) => `result.html?post=${encodeURIComponent(postId)}`;

/** Opens a result's page, handing it the result (21c: a check on the home, and Try this example). */
export function openResult(result: Result): void {
  try {
    sessionStorage.setItem(HANDED, JSON.stringify(result));
  } catch {
    // Storage full or blocked: the result page reads the post itself.
  }
  location.assign(resultUrl(result.post.post_id));
}

/** The result handed over for this post, taken once: a reload, or a link opened in another tab, reads the post again. */
export function handedOver(postId: PostId): Result | null {
  const raw = sessionStorage.getItem(HANDED);
  if (raw === null) return null;
  sessionStorage.removeItem(HANDED);
  try {
    const result = JSON.parse(raw) as Result | null;
    return result?.post?.post_id === postId ? result : null;
  } catch {
    return null;
  }
}

export const links = { howItWorks: 'how-it-works.html', weighting: 'how-it-works.html#evidence', privacy: 'privacy.html' };

const consent = {
  // The version of the notice the user agreed to; a value from before (`true`) is not a version, so the notice shows again.
  get: async () => localStorage.getItem('ct:privacy-agreed'),
  set: async (version: string) => localStorage.setItem('ct:privacy-agreed', version),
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

/** The page whose header link is current; 30's header marks none, so 'privacy' marks nothing, as 'extension' does. */
export type PageName = 'home' | 'result' | 'how' | 'privacy' | 'extension' | 'account' | 'needs';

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

/** The dialogs over a page (26b, 27 to 27g, 22c, 22d) take the ids their screens draw; the privacy policy opens in the same tab (27c). */
export function startSite(page: PageName, view: FlowView = pageView()) {
  const sheetLinks = { howItWorks: links.howItWorks, privacy: links.privacy, privacyOpens: 'same_tab' } as const;
  const flow = new VoteFlow({ panel: view, api, auth, consent, held: heldVote(), feedback, links: sheetLinks, titleId: dialogTitleId });
  const draw = () => document.querySelector('header.ct-site')?.replaceWith(header(auth.current(), page, () => flow.signIn()));
  draw();
  auth.onChange(draw);
  // A full-page sign-in with Google comes back to the page it left; only the result page can send the vote held for it.
  void flow.resumeRedirect(page === 'result');
  reloadOnReturn(flow);
  document.documentElement.dataset.ready = 'true';
  return flow;
}
