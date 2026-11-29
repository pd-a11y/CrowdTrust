import * as f from '../../mock/fixtures.ts';
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { User, Vote } from '../api/types';
import { Panel } from '../panel/controller';
import { renderSheet, type SheetHandlers, type SheetLinks } from '../ui/sheets';
import { fakeAuth, type FakeOptions } from './fake';
import { VoteFlow } from './flow';

/** `agreed`: the notice version this browser remembers; `me`: what GET /me answers; `voteErrorOnce`: the first vote only fails. */
interface Extra {
  agreed?: string | null;
  me?: () => Promise<User>;
  voteErrorOnce?: boolean;
  consentError?: ApiError;
}

function setup(options: FakeOptions = {}, voteError?: ApiError, links: SheetLinks = { howItWorks: '/h', privacy: '/privacy' }, extra: Extra = {}) {
  const calls: string[] = [];
  const consents: string[] = [];
  const auth = fakeAuth(options);
  const api = {
    check: async () => ({ result: f.b13(), fromCache: false }),
    getHistory: async () => f.history.b13,
    getPost: async () => {
      calls.push(`getPost ${await auth.token()}`);
      return f.b13(auth.current() !== null);
    },
    vote: async (id: string, vote: Vote) => {
      calls.push(`vote ${id} ${vote} ${await auth.token()}`);
      if (voteError && !(extra.voteErrorOnce && failed++ > 0)) throw voteError;
      return f.b13Voted();
    },
    // Once the agreement is recorded, GET /me says so, as the server does.
    getMe: async () => (consents.length || !extra.me ? f.user() : extra.me()),
    recordConsent: async (version: string) => {
      if (extra.consentError) throw extra.consentError;
      consents.push(version);
    },
    deleteMe: async () => void calls.push('deleteMe'),
    listMyVotes: async () => f.myVotes(),
  } as unknown as Api;
  let agreed: string | null = extra.agreed ?? null;
  let failed = 0;
  const root = document.createElement('div');
  document.body.replaceChildren(root);
  const ref: { flow?: VoteFlow } = {};
  const panel = new Panel(root, {
    api,
    links: { howItWorks: '/h', weighting: '/h#e', privacy: '/h#d' },
    onVote: (r, v) => void ref.flow!.start(r, v),
    onMenu: () => ref.flow!.menu(),
    account: { myVotes: () => void ref.flow!.account.myVotes(), signOut: () => void ref.flow!.account.signOut(), delete: () => ref.flow!.account.delete() },
  });
  ref.flow = new VoteFlow({ panel, api, auth, consent: { get: async () => agreed, set: async (version: string) => void (agreed = version) }, links });
  return { root, panel, calls, auth, consents };
}

const settle = () => new Promise((r) => setTimeout(r, 0));
const click = async (root: Element, text: string) => {
  const scope = root.querySelector('dialog[open]') ?? root;
  const el = Array.from(scope.querySelectorAll<HTMLElement>('button, a')).find((b) => b.textContent?.trim() === text || b.getAttribute('aria-label') === text);
  if (!el) throw new Error(`No control "${text}"`);
  el.click();
  await settle();
  await settle();
};
const sheetTitle = (root: Element) => root.querySelector('dialog .ct-sheet__title')?.textContent ?? null;

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute('open', '');
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.removeAttribute('open');
  };
});

async function openResult(root: Element, panel: Panel) {
  await panel.showResult(f.b13());
  expect(root.querySelector('.ct-vote')).not.toBeNull();
}

test('Google: 14 → 14b → signed in → vote sent with the token (16)', async () => {
  const { root, panel, calls } = setup();
  await openResult(root, panel);
  await click(root, 'Real');
  expect(sheetTitle(root)).toBe('Sign in to vote');
  expect(calls).toEqual([]);
  await click(root, 'Continue with Google');
  expect(sheetTitle(root)).toBe('Before you sign up');
  await click(root, 'Agree and continue');
  expect(sheetTitle(root)).toBeNull();
  expect(calls).toEqual([`vote ${f.ids.b} real mock-token-sample-google`]);
  expect(root.textContent).toContain('You voted Real. New accounts carry less weight.');
});

test('email: 14c → 14d → I’ve verified it → vote sent', async () => {
  const { root, panel, calls } = setup();
  await openResult(root, panel);
  await click(root, 'Fake');
  await click(root, 'Use email');
  await click(root, 'Agree and continue');
  expect(sheetTitle(root)).toBe('Create an account');
  root.querySelector<HTMLInputElement>('#email')!.value = 'sample.reader@example.com';
  root.querySelector<HTMLInputElement>('#password')!.value = 'samplepassword';
  root.querySelector('dialog form')!.dispatchEvent(new Event('submit', { cancelable: true }));
  await settle();
  expect(sheetTitle(root)).toBe('Verify your email');
  expect(root.textContent).toContain('Your vote for Fake counts once your email is verified.');
  expect(calls).toEqual([]);
  await click(root, 'I’ve verified it');
  expect(calls).toEqual([`vote ${f.ids.b} fake mock-token-sample-email`]);
});

test('the privacy notice says where the data is stored and opens the policy in a new tab (14b)', async () => {
  const { root, panel } = setup();
  await openResult(root, panel);
  await click(root, 'Real');
  await click(root, 'Continue with Google');
  expect(sheetTitle(root)).toBe('Before you sign up');
  expect(Array.from(root.querySelectorAll('dialog .ct-sheet__meta'), (p) => p.textContent)).toEqual([
    'Sign-in is run by Google in the United States. Everything else is stored in Singapore.',
    'Votes are weighted by how often they match later fact-checks. If you delete your account, your votes stay, no longer linked to you.',
  ]);
  const policy = root.querySelector<HTMLAnchorElement>('dialog .ct-sheet__link a')!;
  expect([policy.getAttribute('href'), policy.target, policy.rel, policy.textContent]).toEqual(['/privacy', '_blank', 'noopener', 'Read the privacy policy, opens in a new tab']);
});

test('a host can open the privacy policy in the same tab, as the website does (27c)', () => {
  const on = new Proxy({}, { get: () => () => {} }) as SheetHandlers;
  const links: SheetLinks = { howItWorks: 'how-it-works.html', privacy: 'privacy.html', privacyOpens: 'same_tab' };
  const policy = renderSheet({ kind: 'privacy', next: 'email' }, on, links).querySelector<HTMLAnchorElement>('.ct-sheet__link a')!;
  expect([policy.getAttribute('href'), policy.hasAttribute('target'), policy.textContent]).toEqual(['privacy.html', false, 'Read the privacy policy']);
  const menu = renderSheet({ kind: 'menu', email: null, overResult: false }, on, links);
  const privacy = Array.from(menu.querySelectorAll<HTMLAnchorElement>('.ct-menu__item')).find((a) => a.textContent === 'Privacy')!;
  expect(privacy.hasAttribute('target')).toBe(false);
});

test('signing up from the menu, with no vote waiting: signed-in votes count once the email is verified (14d, 27e)', async () => {
  const { root, panel, calls } = setup();
  await openResult(root, panel);
  root.querySelector<HTMLButtonElement>('[aria-label="Menu"]')!.click();
  await click(root, 'Sign in');
  await click(root, 'Use email');
  await click(root, 'Create an account');
  await click(root, 'Agree and continue');
  expect(sheetTitle(root)).toBe('Create an account');
  root.querySelector<HTMLInputElement>('#email')!.value = 'sample.reader@example.com';
  root.querySelector<HTMLInputElement>('#password')!.value = 'samplepassword';
  root.querySelector('dialog form')!.dispatchEvent(new Event('submit', { cancelable: true }));
  await settle();
  expect(sheetTitle(root)).toBe('Verify your email');
  expect(root.querySelector('dialog .ct-sheet__meta')?.textContent).toBe('Signed-in votes count once your email is verified.');
  expect(calls).toEqual([]);
});

test('a closed Google window shows 14e2 and sends nothing', async () => {
  const { root, panel, calls } = setup({ google: 'cancelled' });
  await openResult(root, panel);
  await click(root, 'Real');
  await click(root, 'Continue with Google');
  await click(root, 'Agree and continue');
  expect(sheetTitle(root)).toBeNull();
  expect(root.textContent).toContain('Sign-in cancelled. Your vote wasn’t sent.');
  expect(calls).toEqual([]);
});

test('a Google failure shows 14e', async () => {
  const { root, panel } = setup({ google: 'failed' });
  await openResult(root, panel);
  await click(root, 'Real');
  await click(root, 'Continue with Google');
  await click(root, 'Agree and continue');
  expect(sheetTitle(root)).toBe('Couldn’t sign you in');
  expect(root.textContent).toContain('Your vote for Real hasn’t been sent.');
});

test('Not now drops the vote', async () => {
  const { root, panel, calls } = setup();
  await openResult(root, panel);
  await click(root, 'Real');
  await click(root, 'Continue with Google');
  await click(root, 'Not now');
  expect(sheetTitle(root)).toBeNull();
  expect(calls).toEqual([]);
});

test('too many votes shows 17', async () => {
  const { root, panel, auth } = setup({}, new ApiError(429, 'rate_limited'));
  await auth.signInWithGoogle();
  await openResult(root, panel);
  await click(root, 'Real');
  expect(root.textContent).toContain('Too many votes. Try again later.');
});

test('account: 19, sign out, delete (19b)', async () => {
  const { root, panel, calls, auth } = setup();
  await auth.signInWithGoogle();
  await openResult(root, panel);
  root.querySelector<HTMLButtonElement>('[aria-label="Menu"]')!.click();
  expect(sheetTitle(root)).toBe('Menu');
  expect(root.querySelector('dialog .ct-sheet__meta')?.textContent).toBe('Signed in as sample.reader@example.com');
  await click(root, 'Account');
  expect(root.querySelector('.ct-appbar__title')?.textContent).toBe('Account');
  expect(root.querySelector('.ct-account__via')?.textContent).toBe('Signed in with Google');
  await click(root, 'Delete account');
  expect(sheetTitle(root)).toBe('Delete your account?');
  await click(root, 'Delete account');
  expect(calls).toContain('deleteMe');
  expect(auth.current()).toBeNull();
  expect(root.querySelector('h1')?.textContent).toBe('New check');
});

test('menu signed out: Sign in, Use email, Forgot password, Check your email (25, 25c, 14f–14h)', async () => {
  const { root, panel } = setup();
  await openResult(root, panel);
  const menu = root.querySelector<HTMLButtonElement>('[aria-label="Menu"]')!;
  menu.focus();
  menu.click();
  expect(sheetTitle(root)).toBe('Menu');
  expect(menu.getAttribute('aria-expanded')).toBe('true');
  await click(root, 'Sign in');
  expect(sheetTitle(root)).toBe('Sign in');
  expect(root.textContent).toContain('Signing in is only needed to vote.');
  await click(root, 'Use email');
  expect(root.querySelector('dialog [name="password"]')?.getAttribute('autocomplete')).toBe('current-password');
  await click(root, 'Forgot password?');
  expect(sheetTitle(root)).toBe('Reset your password');
  root.querySelector<HTMLInputElement>('#email')!.value = 'sample.reader@example.com';
  root.querySelector('dialog form')!.dispatchEvent(new Event('submit', { cancelable: true }));
  await settle();
  expect(sheetTitle(root)).toBe('Check your email');
  await click(root, 'Back to sign in');
  expect(sheetTitle(root)).toBe('Sign in');
  root.querySelector<HTMLAnchorElement>('dialog [aria-label="Back"]')!.click();
  expect(sheetTitle(root)).toBe('Check your email');
  await click(root, 'Close');
  expect(sheetTitle(root)).toBeNull();
  expect(menu.getAttribute('aria-expanded')).toBe('false');
  expect(document.activeElement).toBe(menu);
});

test('Back from Sign in returns to the menu (25c)', async () => {
  const { root, panel } = setup();
  await openResult(root, panel);
  root.querySelector<HTMLButtonElement>('[aria-label="Menu"]')!.click();
  await click(root, 'Sign in');
  root.querySelector<HTMLAnchorElement>('dialog [aria-label="Back"]')!.click();
  expect(sheetTitle(root)).toBe('Menu');
});

test('Your votes rows open the post (19c)', async () => {
  const { root, panel, auth } = setup();
  await auth.signInWithGoogle();
  await openResult(root, panel);
  root.querySelector<HTMLButtonElement>('[aria-label="Menu"]')!.click();
  await click(root, 'Account');
  await click(root, 'Your votes');
  expect(root.querySelector('.ct-appbar__title')?.textContent).toBe('Your votes');
  expect(root.querySelectorAll('.ct-needs__row')).toHaveLength(3);
  root.querySelectorAll<HTMLAnchorElement>('.ct-needs__link')[2]!.click();
  await settle();
  expect(root.querySelector('#verdict-title')?.textContent).toBe('Trust Index 51 out of 100: Uncertain');
});

// The record of consent (system design 4.1.7): the notice comes before sign-up, so the agreement this browser remembers
// is recorded right after sign-in, and a vote from an account without it shows the notice (14b) first.

const signInFromMenu = async (root: Element) => {
  root.querySelector<HTMLButtonElement>('[aria-label="Menu"]')!.click();
  await settle();
  await click(root, 'Sign in');
  await click(root, 'Use email');
  root.querySelector<HTMLInputElement>('#email')!.value = 'sample.reader@example.com';
  root.querySelector<HTMLInputElement>('#password')!.value = 'samplepassword';
  root.querySelector('dialog form')!.dispatchEvent(new Event('submit', { cancelable: true }));
  await settle();
  await settle();
};

const notAgreed = async (): Promise<User> => ({ ...f.user(), privacy_notice_version: null });

test('right after sign-in, the agreement this browser remembers is recorded', async () => {
  const { root, panel, calls, consents } = setup({}, undefined, undefined, { agreed: '1' });
  await openResult(root, panel);
  await click(root, 'Real');
  await click(root, 'Continue with Google');
  expect(sheetTitle(root)).toBeNull();
  expect(consents).toEqual(['1']);
  expect(calls).toEqual([`vote ${f.ids.b} real mock-token-sample-google`]);
});

test('a sign-in with no agreement remembered records none', async () => {
  const { root, panel, consents } = setup();
  await openResult(root, panel);
  await signInFromMenu(root);
  expect(consents).toEqual([]);
});

test('a sign-in with an agreement to another version remembered records none', async () => {
  const { root, panel, consents } = setup({}, undefined, undefined, { agreed: 'true' });
  await openResult(root, panel);
  await signInFromMenu(root);
  expect(consents).toEqual([]);
});

test('an agreement to another version is not sent, and the notice shows again before signing up', async () => {
  const { root, panel, consents } = setup({}, undefined, undefined, { agreed: 'true' });
  await openResult(root, panel);
  await click(root, 'Real');
  await click(root, 'Continue with Google');
  expect(sheetTitle(root)).toBe('Before you sign up');
  expect(consents).toEqual([]);
});

test.each([
  ['has not agreed', notAgreed],
  ['agreed to another version', async (): Promise<User> => ({ ...f.user(), privacy_notice_version: '0' })],
])('an account that %s sees the notice before its vote, and Agree records it and sends the vote (14b)', async (_, me) => {
  const { root, panel, calls, consents, auth } = setup({}, undefined, undefined, { me });
  await auth.signInWithEmail('sample.reader@example.com', 'samplepassword');
  await openResult(root, panel);
  await click(root, 'Real');
  expect(sheetTitle(root)).toBe('Before you sign up');
  expect(calls).toEqual([]);
  await click(root, 'Agree and continue');
  expect(consents).toEqual(['1']);
  expect(calls).toEqual([`vote ${f.ids.b} real mock-token-sample-email`]);
  expect(sheetTitle(root)).toBeNull();
});

test('Not now on the notice before a vote drops the vote', async () => {
  const { root, panel, calls, consents, auth } = setup({}, undefined, undefined, { me: notAgreed });
  await auth.signInWithEmail('sample.reader@example.com', 'samplepassword');
  await openResult(root, panel);
  await click(root, 'Real');
  await click(root, 'Not now');
  expect(sheetTitle(root)).toBeNull();
  expect(calls).toEqual([]);
  expect(consents).toEqual([]);
});

test('a vote refused with consent_required shows the notice, and after Agree the vote is sent again', async () => {
  const refused = new ApiError(403, 'consent_required');
  const failing = async (): Promise<User> => Promise.reject(new ApiError(0, 'network'));
  const { root, panel, calls, consents, auth } = setup({}, refused, undefined, { me: failing, voteErrorOnce: true });
  await auth.signInWithEmail('sample.reader@example.com', 'samplepassword');
  await openResult(root, panel);
  await click(root, 'Real');
  expect(calls).toEqual([`vote ${f.ids.b} real mock-token-sample-email`]);
  expect(sheetTitle(root)).toBe('Before you sign up');
  await click(root, 'Agree and continue');
  expect(consents).toEqual(['1']);
  expect(calls).toEqual([`vote ${f.ids.b} real mock-token-sample-email`, `vote ${f.ids.b} real mock-token-sample-email`]);
  expect(sheetTitle(root)).toBeNull();
});

test('a vote refused with unauthorized asks to sign in, and after signing in again the vote is sent', async () => {
  const { root, panel, calls, auth } = setup({}, new ApiError(401, 'unauthorized'), undefined, { agreed: '1', voteErrorOnce: true });
  await auth.signInWithEmail('sample.reader@example.com', 'samplepassword');
  await openResult(root, panel);
  await click(root, 'Real');
  expect(sheetTitle(root)).toBe('Sign in to vote');
  expect(calls).toEqual([`vote ${f.ids.b} real mock-token-sample-email`]);
  await click(root, 'Continue with Google');
  expect(sheetTitle(root)).toBeNull();
  expect(calls).toEqual([`vote ${f.ids.b} real mock-token-sample-email`, `vote ${f.ids.b} real mock-token-sample-google`]);
});

test('a vote refused with email_not_verified asks to verify, and after verifying the vote is sent', async () => {
  const { root, panel, calls, auth } = setup({}, new ApiError(403, 'email_not_verified'), undefined, { voteErrorOnce: true });
  await auth.signInWithEmail('sample.reader@example.com', 'samplepassword');
  await openResult(root, panel);
  await click(root, 'Fake');
  expect(sheetTitle(root)).toBe('Verify your email');
  expect(root.textContent).toContain('Your vote for Fake counts once your email is verified.');
  await click(root, 'I’ve verified it');
  expect(sheetTitle(root)).toBeNull();
  expect(calls).toEqual([`vote ${f.ids.b} fake mock-token-sample-email`, `vote ${f.ids.b} fake mock-token-sample-email`]);
});

test('when recording the agreement fails, the vote is dropped and the result read again', async () => {
  const { root, panel, calls, auth } = setup({}, undefined, undefined, { me: notAgreed, consentError: new ApiError(503, 'service_unavailable') });
  await auth.signInWithEmail('sample.reader@example.com', 'samplepassword');
  await openResult(root, panel);
  await click(root, 'Real');
  await click(root, 'Agree and continue');
  expect(sheetTitle(root)).toBeNull();
  expect(calls).toEqual(['getPost mock-token-sample-email']);
});
