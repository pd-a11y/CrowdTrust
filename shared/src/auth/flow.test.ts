import * as f from '../../mock/fixtures.ts';
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { Result, User, Vote } from '../api/types';
import { Panel, type LastSeen } from '../panel/controller';
import { renderSheet, type SheetHandlers, type SheetLinks } from '../ui/sheets';
import { fakeAuth, type FakeOptions } from './fake';
import { VoteFlow, type HeldVote } from './flow';
import { AuthError, STATE_WAIT_MS, type AuthUser } from './port';

/** `agreed`: the notice version this browser remembers; `me`: what GET /me answers; `voteErrorOnce`: the first vote only fails. */
interface Extra {
  agreed?: string | null;
  me?: () => Promise<User>;
  voteErrorOnce?: boolean;
  consentError?: ApiError;
  /** The host tells the flow when a result is shown, as the website's result page and the panel do (`onResult`). */
  shown?: boolean;
  /** What POST /checks answers; without it, Sample B's result at once. */
  checks?: () => Promise<Result>;
  /** The scores seen here before (13), as the panel keeps them. */
  lastSeen?: LastSeen;
  /** GET /posts/{id} answers only once this has settled. */
  postAnswers?: Promise<void>;
  /** POST /posts/{id}/vote answers only once this has settled. */
  voteAnswers?: Promise<void>;
  /** The host has dialogs of its own over the result, as the website's 22e and 22f: open while `open` is true. */
  hostDialog?: { open: boolean };
  /** Where a waiting vote is kept while a full-page sign-in has the page, as on the website; the panel has none. */
  held?: ReturnType<typeof heldStore>;
  /** What a full-page sign-in comes back with; null for an app that has none, as the panel. */
  redirected?: (() => Promise<AuthUser | null>) | null;
}

function heldStore(value: HeldVote | null = null) {
  const store = {
    value,
    set: vi.fn((postId: string, vote: Vote) => void (store.value = { postId, vote })),
    take() {
      const held = store.value;
      store.value = null;
      return held;
    },
  };
  return store;
}

function setup(options: FakeOptions = {}, voteError?: ApiError, links: SheetLinks = { howItWorks: '/h', privacy: '/privacy' }, extra: Extra = {}) {
  const calls: string[] = [];
  const consents: string[] = [];
  const auth = fakeAuth(options);
  if (extra.redirected !== undefined) Object.assign(auth, { redirected: extra.redirected ?? undefined });
  const api = {
    check: async () => ({ result: await (extra.checks?.() ?? f.b13()), fromCache: false }),
    getHistory: async () => f.history.b13,
    getPost: async () => {
      calls.push(`getPost ${await auth.token()}`);
      const signedIn = auth.current() !== null;
      if (extra.postAnswers) await extra.postAnswers;
      return f.b13(signedIn);
    },
    vote: async (id: string, vote: Vote) => {
      calls.push(`vote ${id} ${vote} ${await auth.token()}`);
      if (extra.voteAnswers) await extra.voteAnswers;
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
    whenClear: (draw) => ref.flow!.whenClear(draw),
    onDrawn: () => ref.flow?.pageDrawn(),
    onVote: (r, v) => void ref.flow!.start(r, v),
    onMenu: () => ref.flow!.menu(),
    onResult: (r) => void (r && extra.shown && ref.flow!.resultShown()),
    account: { myVotes: () => void ref.flow!.account.myVotes(), signOut: () => void ref.flow!.account.signOut(), delete: () => ref.flow!.account.delete() },
    lastSeen: extra.lastSeen,
  });
  const hostDialog = extra.hostDialog;
  if (hostDialog) Object.assign(panel, { hostDialogOpen: () => hostDialog.open });
  ref.flow = new VoteFlow({ panel, api, auth, consent: { get: async () => agreed, set: async (version: string) => void (agreed = version) }, held: extra.held, links });
  return { root, panel, calls, auth, consents, api, flow: ref.flow };
}

// Under fake timers a click's work is let run by advancing them, so no test depends on how fast the machine is.
const settle = () => (vi.isFakeTimers() ? vi.advanceTimersByTimeAsync(0) : new Promise((r) => setTimeout(r, 0)));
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

test('after a sign-in the account is read again: another one that has not agreed sees the notice before its vote', async () => {
  const accounts = [async () => f.user(), notAgreed];
  const { root, panel, calls, auth } = setup({}, new ApiError(401, 'unauthorized'), undefined, {
    agreed: '1',
    voteErrorOnce: true,
    consentError: new ApiError(503, 'service_unavailable'),
    me: () => accounts.shift()!(),
  });
  await auth.signInWithEmail('sample.reader@example.com', 'samplepassword');
  await openResult(root, panel);
  await click(root, 'Real');
  await click(root, 'Continue with Google');
  expect(sheetTitle(root)).toBe('Before you sign up');
  expect(calls).toEqual([`vote ${f.ids.b} real mock-token-sample-email`]);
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

test.each<[string, ApiError, string]>([
  ['unauthorized', new ApiError(401, 'unauthorized'), 'Continue with Google'],
  ['email_not_verified', new ApiError(403, 'email_not_verified'), 'I’ve verified it'],
  ['consent_required', new ApiError(403, 'consent_required'), 'Agree and continue'],
])('a vote refused with %s is sent again after that, also when the Menu was opened while it was out', async (_, refused, putRight) => {
  let answer!: () => void;
  const { root, panel, calls, auth, flow } = setup({}, refused, undefined, { agreed: '1', voteErrorOnce: true, voteAnswers: new Promise((r) => (answer = r)) });
  await auth.signInWithEmail('sample.reader@example.com', 'samplepassword');
  await openResult(root, panel);
  await click(root, 'Real');
  flow.menu();
  answer();
  await settle();
  await click(root, putRight);
  expect(calls.filter((c) => c.startsWith('vote '))).toHaveLength(2);
  expect(root.textContent).toContain('You voted Real.');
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

/**
 * The sign-in state arrives late, as Firebase's does: the first request of a page load, or of the panel, went out
 * without the token, so the open result is read again with it once, when the state is known and the reader signed in.
 */
describe('the sign-in state, known a moment after the start', () => {
  const READER = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' } as const;
  const LATE = 300;
  const flush = () => vi.advanceTimersByTimeAsync(0);

  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  test('arriving after the result is shown: the result is read again with the token, once', async () => {
    const { panel, calls } = setup({ user: READER, late: LATE }, undefined, undefined, { shown: true });
    await panel.showResult(f.b13());
    await flush();
    expect(calls).toEqual([]);
    await vi.advanceTimersByTimeAsync(LATE);
    expect(calls).toEqual(['getPost mock-token-sample-google']);
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
    await panel.showResult(f.b13());
    await vi.advanceTimersByTimeAsync(STATE_WAIT_MS);
    expect(calls).toEqual(['getPost mock-token-sample-google']);
  });

  test('arriving before the first result is shown: that result is read again with the token, once', async () => {
    const { panel, calls } = setup({ user: READER, late: LATE }, undefined, undefined, { shown: true });
    await vi.advanceTimersByTimeAsync(LATE);
    expect(calls).toEqual([]);
    await panel.showResult(f.b13());
    await flush();
    expect(calls).toEqual(['getPost mock-token-sample-google']);
    await panel.showResult(f.b13());
    await flush();
    expect(calls).toEqual(['getPost mock-token-sample-google']);
  });

  test('a reader signed out asks for nothing again', async () => {
    const { panel, calls } = setup({ late: LATE }, undefined, undefined, { shown: true });
    await panel.showResult(f.b13());
    await vi.advanceTimersByTimeAsync(LATE);
    await panel.showResult(f.b13());
    await vi.advanceTimersByTimeAsync(STATE_WAIT_MS);
    expect(calls).toEqual([]);
  });

  test('a state that does not arrive within STATE_WAIT_MS asks for nothing again, when it comes or after', async () => {
    const { panel, calls, auth } = setup({ user: READER, late: STATE_WAIT_MS * 2 }, undefined, undefined, { shown: true });
    await panel.showResult(f.b13());
    await vi.advanceTimersByTimeAsync(STATE_WAIT_MS * 2);
    expect(auth.current()).toEqual(READER);
    await panel.showResult(f.b13());
    await flush();
    expect(calls).toEqual([]);
  });

  test('a sign-in in the flow before the state arrives reads the result itself: the arrival asks for nothing more', async () => {
    const { root, panel, calls } = setup({ late: LATE }, undefined, undefined, { shown: true });
    await openResult(root, panel);
    root.querySelector<HTMLButtonElement>('[aria-label="Menu"]')!.click();
    await click(root, 'Sign in');
    await click(root, 'Continue with Google');
    await click(root, 'Agree and continue');
    expect(calls).toEqual(['getPost mock-token-sample-google']);
    await vi.advanceTimersByTimeAsync(LATE + STATE_WAIT_MS);
    expect(calls).toEqual(['getPost mock-token-sample-google']);
  });

  test('a reader known at once: the first result shown causes no second read', async () => {
    const { panel, calls } = setup({ user: READER }, undefined, undefined, { shown: true });
    await panel.showResult(f.b13());
    await vi.advanceTimersByTimeAsync(STATE_WAIT_MS);
    expect(calls).toEqual([]);
  });

  test('arriving while a sheet is open (Sign in to vote): the sheet stays, and the result is redrawn once it closes', async () => {
    const { root, panel, calls } = setup({ user: READER, late: LATE }, undefined, undefined, { shown: true });
    await openResult(root, panel);
    await click(root, 'Real');
    const sheet = root.querySelector('dialog')!;
    expect(sheetTitle(root)).toBe('Sign in to vote');
    await vi.advanceTimersByTimeAsync(LATE);
    expect(calls).toEqual(['getPost mock-token-sample-google']);
    expect(sheet.isConnected).toBe(true);
    expect(sheetTitle(root)).toBe('Sign in to vote');
    expect(panel.currentResult?.crowd).toEqual(f.b13().crowd);
    await click(root, 'Close');
    expect(sheetTitle(root)).toBeNull();
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
    expect(calls).toEqual(['getPost mock-token-sample-google']);
  });

  test('the focus goes back to the button that opened the sheet, as it stands in the result redrawn', async () => {
    const { root, panel } = setup({ user: READER, late: LATE }, undefined, undefined, { shown: true });
    await openResult(root, panel);
    // The second of two buttons of one kind.
    const real = () => Array.from(root.querySelectorAll<HTMLElement>('.ct-vote button')).find((b) => b.textContent === 'Real')!;
    const before = real();
    before.focus();
    await click(root, 'Real');
    await vi.advanceTimersByTimeAsync(LATE);
    await click(root, 'Close');
    expect(before.isConnected).toBe(false);
    expect(document.activeElement).toBe(real());
  });

  test('an answer that lands while Menu is open waits for it to close', async () => {
    let answer!: () => void;
    const postAnswers = new Promise<void>((r) => (answer = r));
    const { root, panel, calls } = setup({ user: READER, late: LATE }, undefined, undefined, { shown: true, postAnswers });
    await openResult(root, panel);
    await vi.advanceTimersByTimeAsync(LATE);
    expect(calls).toEqual(['getPost mock-token-sample-google']);
    root.querySelector<HTMLButtonElement>('[aria-label="Menu"]')!.click();
    answer();
    await settle();
    expect(sheetTitle(root)).toBe('Menu');
    expect(panel.currentResult?.crowd).toEqual(f.b13().crowd);
    await click(root, 'Close');
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
  });

  test('an answer for a result that has changed since (a vote) is not drawn', async () => {
    let answer!: () => void;
    const postAnswers = new Promise<void>((r) => (answer = r));
    const { root, panel, calls } = setup({ user: READER, late: LATE }, undefined, undefined, { shown: true, postAnswers });
    await openResult(root, panel);
    await vi.advanceTimersByTimeAsync(LATE);
    await click(root, 'Real');
    expect(calls).toEqual(['getPost mock-token-sample-google', `vote ${f.ids.b} real mock-token-sample-google`]);
    expect(root.textContent).toContain('You voted Real.');
    answer();
    await settle();
    expect(root.textContent).toContain('You voted Real.');
  });

  test('arriving while Details is open: Back shows the result read with the token', async () => {
    const { root, panel, calls } = setup({ user: READER, late: LATE }, undefined, undefined, { shown: true });
    await openResult(root, panel);
    root.querySelector<HTMLAnchorElement>('.ct-links a:first-child')!.click();
    await settle();
    expect(panel.current.kind).toBe('details');
    await vi.advanceTimersByTimeAsync(LATE);
    expect(calls).toEqual(['getPost mock-token-sample-google']);
    expect(panel.current.kind).toBe('details');
    root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
    const view = panel.current;
    expect(view.kind === 'result' && view.result.crowd).toEqual(f.b13(true).crowd);
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
  });

  test('arriving while a dialog of the host is open (22e): the answer waits, and the host’s closed draws it, once', async () => {
    const hostDialog = { open: false };
    const { root, panel, calls, flow } = setup({ user: READER, late: LATE }, undefined, undefined, { shown: true, hostDialog });
    await openResult(root, panel);
    hostDialog.open = true;
    const update = vi.spyOn(panel, 'update');
    await vi.advanceTimersByTimeAsync(LATE);
    expect(calls).toEqual(['getPost mock-token-sample-google']);
    expect(update).not.toHaveBeenCalled();
    expect(panel.currentResult?.crowd).toEqual(f.b13().crowd);
    hostDialog.open = false;
    flow.hostDialogClosed();
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
    flow.hostDialogClosed();
    expect(update).toHaveBeenCalledTimes(1);
  });

  test('an answer kept while a dialog of the host was open is not drawn over another result shown since', async () => {
    const hostDialog = { open: false };
    const { root, panel, calls, flow } = setup({ user: READER, late: LATE }, undefined, undefined, { shown: true, hostDialog });
    await openResult(root, panel);
    hostDialog.open = true;
    await vi.advanceTimersByTimeAsync(LATE);
    expect(calls).toEqual(['getPost mock-token-sample-google']);
    expect(panel.currentResult?.crowd).toEqual(f.b13().crowd);
    const other = f.b13();
    await panel.showResult(other);
    hostDialog.open = false;
    flow.hostDialogClosed();
    expect(panel.currentResult).toBe(other);
  });

  test('too many votes (17) is drawn on the result read with the token, when it landed while the vote was out', async () => {
    let answer!: () => void;
    const postAnswers = new Promise<void>((r) => (answer = r));
    let refuse!: () => void;
    const voteAnswers = new Promise<void>((r) => (refuse = r));
    const { root, panel, calls } = setup({ user: READER, late: LATE }, new ApiError(429, 'rate_limited'), undefined, { shown: true, postAnswers, voteAnswers });
    await openResult(root, panel);
    await vi.advanceTimersByTimeAsync(LATE);
    await click(root, 'Real');
    expect(calls).toEqual(['getPost mock-token-sample-google', `vote ${f.ids.b} real mock-token-sample-google`]);
    answer();
    await settle();
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
    refuse();
    await settle();
    expect(root.textContent).toContain('Too many votes. Try again later.');
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
  });

  test('too many votes (17) stays when the post read with the token lands after it', async () => {
    let answer!: () => void;
    const postAnswers = new Promise<void>((r) => (answer = r));
    const { root, panel } = setup({ user: READER, late: LATE }, new ApiError(429, 'rate_limited'), undefined, { shown: true, postAnswers });
    await openResult(root, panel);
    await vi.advanceTimersByTimeAsync(LATE);
    await click(root, 'Real');
    await settle();
    expect(root.textContent).toContain('Too many votes. Try again later.');
    expect(panel.currentResult?.crowd).toEqual(f.b13().crowd);
    answer();
    await settle();
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
    expect(root.textContent).toContain('Too many votes. Try again later.');
  });
});

// Until the vote's answer is drawn, the two buttons don't respond (4.3.2, B.5).
describe('the vote buttons', () => {
  const READER = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' as const };
  const VOTE = `vote ${f.ids.b} real mock-token-sample-google`;
  const voted = (root: Element) => root.textContent!.includes('You voted Real.');
  function held<T = void>() {
    let answer!: (value: T) => void;
    const answers = new Promise<T>((r) => (answer = r));
    return { answer, answers };
  }

  test('taps while the vote is out send nothing, and the vote is the first tap’s', async () => {
    const { answer, answers } = held();
    const { root, panel, calls } = setup({ user: READER }, undefined, undefined, { voteAnswers: answers });
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Real');
    await click(root, 'Fake');
    expect(calls).toEqual([VOTE]);
    answer();
    await settle();
    expect(calls).toEqual([VOTE]);
    expect(voted(root)).toBe(true);
  });

  test('nor while the account is read before the vote', async () => {
    const { answer, answers } = held<User>();
    const { root, panel, calls } = setup({ user: READER }, undefined, undefined, { me: () => answers });
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Fake');
    expect(calls).toEqual([]);
    answer(f.user());
    await settle();
    await settle();
    expect(calls).toEqual([VOTE]);
    expect(voted(root)).toBe(true);
  });

  test('nor do they change the vote that the notice then holds', async () => {
    const { answer, answers } = held<User>();
    const { root, panel, calls } = setup({ user: READER }, undefined, undefined, { me: () => answers });
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Fake');
    answer(await notAgreed());
    await settle();
    expect(sheetTitle(root)).toBe('Before you sign up');
    await click(root, 'Agree and continue');
    expect(calls).toEqual([VOTE]);
  });

  test('nor while the account is read after it, before the answer is drawn', async () => {
    const { answer, answers } = held<User>();
    let reads = 0;
    const me = () => (++reads === 1 ? Promise.reject(new ApiError(0, 'network')) : answers);
    const { root, panel, calls } = setup({ user: READER }, undefined, undefined, { me });
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Real');
    expect([calls, reads, voted(root)]).toEqual([[VOTE], 2, false]);
    answer(f.user());
    await settle();
    expect(calls).toEqual([VOTE]);
    expect(voted(root)).toBe(true);
  });

  test('nor while the vote that waited for a sign-in is out', async () => {
    const { answer, answers } = held();
    const { root, panel, calls } = setup({}, undefined, undefined, { agreed: '1', voteAnswers: answers });
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Continue with Google');
    expect(sheetTitle(root)).toBeNull();
    await click(root, 'Fake');
    await click(root, 'Real');
    expect(calls).toEqual([VOTE]);
    answer();
    await settle();
    expect(calls).toEqual([VOTE]);
    expect(voted(root)).toBe(true);
  });

  test('a vote held for a sign-in is not sent beside one on its way', async () => {
    const { answer, answers } = held();
    const { root, panel, calls, auth, flow } = setup({ user: READER }, undefined, undefined, { agreed: '1', voteAnswers: answers });
    await openResult(root, panel);
    await click(root, 'Real');
    // Out of the reader's reach: a vote is held only while none is out. The send itself refuses it all the same.
    Object.assign(flow, { vote: 'fake', target: f.b13() });
    await auth.signInWithGoogle();
    await (flow as unknown as { send(): Promise<void> }).send();
    expect(calls).toEqual([VOTE]);
    answer();
    await settle();
    expect(calls).toEqual([VOTE]);
  });

  test('after too many votes (17) the next tap sends', async () => {
    const { root, panel, calls } = setup({ user: READER }, new ApiError(429, 'rate_limited', null, 60), undefined, { voteErrorOnce: true });
    await openResult(root, panel);
    await click(root, 'Real');
    expect(root.textContent).toContain('Too many votes. Try again later.');
    // The line stands where the buttons were; they are there again when the post is opened again.
    await openResult(root, panel);
    await click(root, 'Real');
    expect(calls).toEqual([VOTE, VOTE]);
    expect(voted(root)).toBe(true);
  });

  test('a vote that failed reads the post once, with the buttons waiting for it; then the next tap sends', async () => {
    const { answer, answers } = held();
    const { root, panel, calls, api } = setup({ user: READER }, new ApiError(503, 'service_unavailable'), undefined, { voteErrorOnce: true, postAnswers: answers });
    const getPost = vi.spyOn(api, 'getPost');
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Real');
    expect(calls).toEqual([VOTE, 'getPost mock-token-sample-google']);
    expect(getPost.mock.calls).toEqual([[f.ids.b, { retry: false }]]);
    answer();
    await settle();
    await click(root, 'Real');
    expect(calls).toEqual([VOTE, 'getPost mock-token-sample-google', VOTE]);
    expect(voted(root)).toBe(true);
  });

  test('a read that fails too leaves the buttons as they were', async () => {
    const { root, panel, calls, api } = setup({ user: READER }, new ApiError(0, 'network'), undefined, { voteErrorOnce: true });
    vi.spyOn(api, 'getPost').mockRejectedValue(new ApiError(0, 'network'));
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Real');
    expect(calls).toEqual([VOTE, VOTE]);
    expect(voted(root)).toBe(true);
  });

  test('an answer that can’t be drawn leaves them as they were', async () => {
    const { root, panel, calls, flow } = setup({ user: READER });
    await openResult(root, panel);
    const update = vi.spyOn(panel, 'update').mockImplementation(() => {
      throw new Error('drawing');
    });
    await expect(flow.start(f.b13(), 'real')).rejects.toThrow('drawing');
    update.mockRestore();
    await click(root, 'Real');
    expect(calls.filter((call) => call === VOTE)).toHaveLength(2);
    expect(voted(root)).toBe(true);
  });

  test('the notice ends the wait: the vote is held there, and Not now gives the buttons back', async () => {
    const { answer, answers } = held();
    const { root, panel, calls } = setup({ user: READER }, undefined, undefined, { me: notAgreed, voteAnswers: answers });
    await openResult(root, panel);
    await click(root, 'Real');
    expect(sheetTitle(root)).toBe('Before you sign up');
    await click(root, 'Not now');
    await click(root, 'Real');
    expect(sheetTitle(root)).toBe('Before you sign up');
    await click(root, 'Agree and continue');
    await click(root, 'Fake');
    expect(calls).toEqual([VOTE]);
    answer();
    await settle();
    expect(calls).toEqual([VOTE]);
    expect(voted(root)).toBe(true);
  });

  test('a vote’s answer that comes after another post was opened is not drawn over it (4.1.3)', async () => {
    for (const error of [undefined, new ApiError(429, 'rate_limited')]) {
      const { answer, answers } = held();
      const { root, panel, calls } = setup({ user: READER }, error, undefined, { voteAnswers: answers });
      await openResult(root, panel);
      await click(root, 'Real');
      await panel.showResult(f.d13());
      answer();
      await settle();
      expect(calls).toEqual([VOTE]);
      expect(panel.currentResult).toEqual(f.d13());
      expect(panel.current).toMatchObject({ kind: 'result', notice: null });
    }
  });
});

test('a post read again after signing out is read as any other, with its retries', async () => {
  const { root, panel, auth, api, flow } = setup();
  await auth.signInWithGoogle();
  await openResult(root, panel);
  const getPost = vi.spyOn(api, 'getPost');
  await flow.account.signOut();
  expect(getPost.mock.calls).toEqual([[f.ids.b, undefined]]);
});

describe('Your votes, when they come late', () => {
  async function asked() {
    let answer!: () => void;
    const held = new Promise<void>((r) => (answer = r));
    const s = setup();
    await s.auth.signInWithGoogle();
    vi.spyOn(s.api, 'listMyVotes').mockImplementation(async () => (await held, f.myVotes()));
    await openResult(s.root, s.panel);
    s.root.querySelector<HTMLButtonElement>('[aria-label="Menu"]')!.click();
    await click(s.root, 'Account');
    await click(s.root, 'Your votes');
    return { ...s, answer };
  }
  const title = (root: Element) => root.querySelector('.ct-appbar__title')?.textContent ?? null;

  test('are drawn while the account page is open, once however often they were asked for', async () => {
    const { root, answer } = await asked();
    await click(root, 'Your votes');
    expect(title(root)).toBe('Account');
    answer();
    await settle();
    expect(title(root)).toBe('Your votes');
    root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
    expect(title(root)).toBe('Account');
  });

  test('are drawn after Clear data on this device, which stays on the account page', async () => {
    const { root, answer } = await asked();
    await click(root, 'Clear data on this device');
    expect(root.textContent).toContain('Data on this device cleared.');
    answer();
    await settle();
    expect(title(root)).toBe('Your votes');
  });

  test('are dropped once the reader has gone back', async () => {
    const { root, panel, answer } = await asked();
    root.querySelector<HTMLAnchorElement>('.ct-appbar a')!.click();
    answer();
    await settle();
    expect(title(root)).toBeNull();
    expect(panel.current.kind).toBe('result');
  });
});

// What is drawn renders the panel again, which would take an open sheet away with what was typed in it.
describe('an answer that comes while a sheet is open', () => {
  const READER = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' as const };
  const held = () => {
    let answer!: () => void;
    const answers = new Promise<void>((r) => (answer = r));
    return { answer, answers };
  };

  test.each<[string, ApiError | undefined, string]>([
    ['the vote’s answer', undefined, 'You voted Real.'],
    ['too many votes (17)', new ApiError(429, 'rate_limited'), 'Too many votes. Try again later.'],
  ])('%s waits until the sheet has closed, and what was typed in it stays', async (_, error, drawn) => {
    const { answer, answers } = held();
    const { root, panel, flow } = setup({ user: READER }, error, undefined, { voteAnswers: answers });
    await openResult(root, panel);
    await click(root, 'Real');
    flow.report();
    const note = root.querySelector<HTMLTextAreaElement>('dialog textarea')!;
    note.value = 'The fact-check is of another post.';
    answer();
    await settle();
    expect(sheetTitle(root)).toBe('Report a problem');
    expect(root.querySelector<HTMLTextAreaElement>('dialog textarea')?.value).toBe('The fact-check is of another post.');
    expect(root.textContent).not.toContain(drawn);
    await click(root, 'Close');
    expect(sheetTitle(root)).toBeNull();
    expect(root.textContent).toContain(drawn);
    // Drawn once: the next sheet that closes brings nothing back.
    const update = vi.spyOn(panel, 'update');
    flow.report();
    await click(root, 'Close');
    expect(update).not.toHaveBeenCalled();
  });

  test('so does the read after a vote that failed', async () => {
    const { answer, answers } = held();
    const { root, panel, flow } = setup({ user: READER }, new ApiError(503, 'service_unavailable'), undefined, { postAnswers: answers });
    await openResult(root, panel);
    await click(root, 'Real');
    flow.report();
    answer();
    await settle();
    expect(sheetTitle(root)).toBe('Report a problem');
    expect(panel.currentResult?.crowd).toEqual(f.b13().crowd);
    await click(root, 'Close');
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
  });

  test('over a dialog of the host (22e) the vote’s answer waits too, and the read with the token, older, is dropped', async () => {
    const vote = held();
    const post = held();
    const hostDialog = { open: false };
    const { root, panel, auth, flow } = setup({ user: READER, late: 1 }, undefined, undefined, { shown: true, voteAnswers: vote.answers, postAnswers: post.answers, hostDialog });
    await openResult(root, panel);
    await auth.ready();
    await settle();
    await click(root, 'Real');
    hostDialog.open = true;
    post.answer();
    vote.answer();
    await settle();
    await settle();
    expect(panel.currentResult?.crowd?.user_vote).toBeFalsy();
    hostDialog.open = false;
    const update = vi.spyOn(panel, 'update');
    flow.hostDialogClosed();
    expect(root.textContent).toContain('You voted Real.');
    expect(update).toHaveBeenCalledTimes(1);
  });

  test('a kept answer is not drawn over the result shown since', async () => {
    const { answer, answers } = held();
    const { root, panel, flow } = setup({ user: READER }, undefined, undefined, { voteAnswers: answers });
    await openResult(root, panel);
    await click(root, 'Real');
    flow.report();
    answer();
    await settle();
    const other = f.b13();
    await panel.showResult(other);
    flow.report();
    await click(root, 'Close');
    expect(panel.currentResult).toBe(other);
  });

  test('a sheet that a check’s result has taken away keeps no answer back', async () => {
    const { root, panel, flow } = setup({ user: READER });
    await openResult(root, panel);
    flow.report();
    await panel.showResult(f.b13());
    expect(sheetTitle(root)).toBeNull();
    await click(root, 'Real');
    expect(root.textContent).toContain('You voted Real.');
  });

  test('Your votes don’t take Delete account away; asked for again, they are shown', async () => {
    const { answer, answers } = held();
    const { root, panel, api, auth } = setup();
    await auth.signInWithGoogle();
    vi.spyOn(api, 'listMyVotes').mockImplementation(async () => (await answers, f.myVotes()));
    await openResult(root, panel);
    panel.showAccount('sample.reader@example.com', 'google');
    await click(root, 'Your votes');
    await click(root, 'Delete account');
    answer();
    await settle();
    expect(sheetTitle(root)).toBe('Delete your account?');
    await click(root, 'Cancel');
    expect(panel.current.kind).toBe('account');
    await click(root, 'Your votes');
    expect(panel.current.kind).toBe('votes');
  });
});

// The read asked for before the vote's answer is older than it: drawn over it, the two buttons would come back.
describe('a read that ends after a vote has been answered', () => {
  const READER = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' as const };

  /** Signed in from the header, with the result's read still out. */
  async function reading(extra: Extra = {}) {
    let read!: () => void;
    const s = setup({}, undefined, undefined, { agreed: '1', postAnswers: new Promise((r) => (read = r)), ...extra });
    await openResult(s.root, s.panel);
    s.flow.signIn();
    await click(s.root, 'Continue with Google');
    expect(sheetTitle(s.root)).toBeNull();
    expect(s.calls).toEqual(['getPost mock-token-sample-google']);
    return { ...s, read: async () => (read(), await settle(), settle()) };
  }

  test('is dropped', async () => {
    const { root, read } = await reading();
    await click(root, 'Real');
    expect(root.textContent).toContain('You voted Real.');
    await read();
    expect(root.textContent).toContain('You voted Real.');
    expect(root.querySelector('.ct-vote')).toBeNull();
  });

  test.each([
    ['before', true],
    ['after', false],
  ])('is dropped when the vote’s answer, %s it, waits under a sheet', async (_, voteFirst) => {
    let voted!: () => void;
    const { root, read, flow } = await reading({ voteAnswers: new Promise((r) => (voted = r)) });
    await click(root, 'Real');
    flow.report();
    if (voteFirst) voted();
    await settle();
    await read();
    voted();
    await settle();
    expect(sheetTitle(root)).toBe('Report a problem');
    await click(root, 'Close');
    expect(root.textContent).toContain('You voted Real.');
  });

  test('one asked for after the answer is drawn', async () => {
    const { root, panel, api } = setup({ user: READER });
    await openResult(root, panel);
    await click(root, 'Real');
    expect(root.textContent).toContain('You voted Real.');
    await panel.showResult(f.b13());
    vi.spyOn(api, 'vote').mockRejectedValueOnce(new ApiError(409, 'already_voted'));
    await click(root, 'Real');
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
  });

  test('a vote that fails answers nothing: the read asked for before it is drawn', async () => {
    const { root, panel, read, api } = await reading();
    vi.spyOn(api, 'vote').mockRejectedValueOnce(new ApiError(429, 'rate_limited'));
    await click(root, 'Real');
    await read();
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
  });
});

// The agreement is sent again while the service is busy, and the sheet it waits in can be left meanwhile.
describe('a sign-in or an agreement that ends after the reader has gone on', () => {
  function waiting(options: FakeOptions, extra: Extra = {}) {
    const s = setup(options, undefined, undefined, { agreed: '1', ...extra });
    let agree!: () => void;
    let refuse!: (error: unknown) => void;
    const once = new Promise<undefined>((resolve, reject) => ((agree = () => resolve(undefined)), (refuse = reject)));
    vi.spyOn(s.api, 'recordConsent').mockImplementationOnce(() => once);
    return { ...s, agree: async () => (agree(), await settle(), settle()), refuse: async () => (refuse(new ApiError(503, 'service_unavailable')), await settle(), settle()) };
  }
  const VOTE = `vote ${f.ids.b} real mock-token-sample-google`;

  test('the sign-in leaves the sheet opened since, and the result is read again when that closes', async () => {
    const { root, panel, calls, flow, agree } = waiting({});
    await openResult(root, panel);
    flow.signIn();
    await click(root, 'Continue with Google');
    await click(root, 'Close');
    flow.report();
    await agree();
    expect(sheetTitle(root)).toBe('Report a problem');
    expect(calls).toEqual(['getPost mock-token-sample-google']);
    expect(panel.currentResult?.crowd).toEqual(f.b13().crowd);
    await click(root, 'Close');
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
  });

  test.each([
    ['doesn’t put Verify your email over it', true],
    ['shows Verify your email when no sheet is open', false],
  ])('a sign-in with the email not verified %s', async (_, reporting) => {
    const { root, panel, flow, agree } = waiting({});
    await openResult(root, panel);
    flow.signIn();
    await click(root, 'Use email');
    await click(root, 'Create an account');
    root.querySelector<HTMLInputElement>('#email')!.value = 'sample.reader@example.com';
    root.querySelector<HTMLInputElement>('#password')!.value = 'samplepassword';
    root.querySelector<HTMLFormElement>('dialog form')!.requestSubmit();
    await settle();
    // Escape.
    root.querySelector('dialog')!.dispatchEvent(new Event('cancel', { cancelable: true }));
    expect(sheetTitle(root)).toBeNull();
    if (reporting) flow.report();
    await agree();
    expect(sheetTitle(root)).toBe(reporting ? 'Report a problem' : 'Verify your email');
  });

  test.each([
    ['recorded', true],
    ['refused', false],
  ])('an agreement %s late leaves the notice opened since, and the vote held there', async (_, recorded) => {
    const s = waiting({ user: { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' } }, { me: notAgreed });
    const { root, panel, calls } = s;
    await openResult(root, panel);
    await click(root, 'Fake');
    await click(root, 'Agree and continue');
    await click(root, 'Not now');
    await click(root, 'Real');
    expect(sheetTitle(root)).toBe('Before you sign up');
    const notice = root.querySelector('dialog');
    await (recorded ? s.agree() : s.refuse());
    expect(root.querySelector('dialog')).toBe(notice);
    expect(calls).toEqual([]);
    await click(root, 'Agree and continue');
    expect(calls).toEqual([VOTE]);
    expect(root.textContent).toContain('You voted Real.');
  });

  test('an agreement recorded late is known to the next tap: the notice does not come again', async () => {
    let account: () => Promise<User> = notAgreed;
    const { root, panel, calls, agree } = waiting({ user: { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' } }, { me: () => account() });
    await openResult(root, panel);
    await click(root, 'Fake');
    await click(root, 'Agree and continue');
    await click(root, 'Not now');
    await click(root, 'Real');
    expect(sheetTitle(root)).toBe('Before you sign up');
    account = async () => f.user();
    await agree();
    await click(root, 'Not now');
    await click(root, 'Real');
    expect(sheetTitle(root)).toBeNull();
    expect(calls).toEqual([VOTE]);
  });

  test('one whose sheet is still open goes on as before', async () => {
    const { root, panel, calls, agree } = waiting({});
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Continue with Google');
    expect(sheetTitle(root)).toBe('Sign in to vote');
    await agree();
    expect(sheetTitle(root)).toBeNull();
    expect(calls).toEqual([VOTE]);
  });
});

test('Continue with Google asks for the sign-in within the tap: no timer runs before it', async () => {
  const { root, panel, auth } = setup({}, undefined, undefined, { agreed: '1' });
  await openResult(root, panel);
  await click(root, 'Real');
  const google = vi.spyOn(auth, 'signInWithGoogle').mockReturnValue(new Promise(() => {}));
  vi.useFakeTimers();
  const buttons = Array.from(root.querySelectorAll<HTMLElement>('dialog button'));
  buttons.find((b) => b.textContent?.trim() === 'Continue with Google')!.click();
  for (let i = 0; i < 10; i++) await Promise.resolve();
  vi.useRealTimers();
  expect(google).toHaveBeenCalledTimes(1);
});

describe('a full-page sign-in with Google (4.1.7): the page leaves', () => {
  /** Google has the page from the press on: `beforeLeave` has run, and the promise never settles, or `fail` refuses it. */
  function leaving(options: FakeOptions = {}, extra: Extra = {}) {
    const s = setup(options, undefined, undefined, { agreed: '1', held: heldStore(), ...extra });
    let fail!: (e: unknown) => void;
    const google = vi.spyOn(s.auth, 'signInWithGoogle').mockImplementation((beforeLeave) => {
      beforeLeave?.();
      return new Promise((_, reject) => (fail = reject));
    });
    return { ...s, held: extra.held ?? null, google, fail: async (e: unknown) => (fail(e), settle(), settle()) };
  }
  const VOTE = { postId: f.ids.b, vote: 'real' };

  test('the vote that waits is kept for the load after, and nothing is sent', async () => {
    const held = heldStore();
    const { root, panel, calls, flow } = leaving({}, { held });
    await openResult(root, panel);
    await click(root, 'Real');
    expect([held.value, flow.away]).toEqual([null, false]);
    await click(root, 'Continue with Google');
    expect([held.value, flow.away]).toEqual([VOTE, true]);
    expect(calls).toEqual([]);
  });

  test('a sign-in from the header keeps nothing, and knows that it left', async () => {
    const held = heldStore();
    const { root, panel, flow } = leaving({}, { held });
    await openResult(root, panel);
    // A vote dropped before is not kept either.
    await click(root, 'Real');
    await click(root, 'Close');
    flow.signIn();
    await click(root, 'Continue with Google');
    expect(held.set).not.toHaveBeenCalled();
    expect(flow.away).toBe(true);
  });

  test('a popup keeps nothing: the vote is sent from memory, once', async () => {
    const held = heldStore();
    const { root, panel, calls, flow } = setup({}, undefined, undefined, { agreed: '1', held });
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Continue with Google');
    expect(calls).toEqual([`vote ${f.ids.b} real mock-token-sample-google`]);
    expect(held.set).not.toHaveBeenCalled();
    expect(flow.away).toBe(false);
  });

  test.each([
    ['fails to start shows 14e, with nothing kept; Try again keeps it again', 'failed', 'Couldn’t sign you in'],
    ['is called off shows the cancelled line, with nothing kept', 'cancelled', null],
  ] as const)('one that %s', async (_, code, sheet) => {
    const held = heldStore();
    const { root, panel, calls, flow, fail } = leaving({}, { held });
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Continue with Google');
    await fail(new AuthError(code));
    expect([held.value, flow.away]).toEqual([null, false]);
    expect(sheetTitle(root)).toBe(sheet);
    if (sheet) {
      expect(root.textContent).toContain('Your vote for Real hasn’t been sent.');
      await click(root, 'Try again');
      expect([held.value, flow.away]).toEqual([VOTE, true]);
    } else expect(root.textContent).toContain('Sign-in cancelled. Your vote wasn’t sent.');
    expect(calls).toEqual([]);
  });

  test.each(['Close', 'Escape'])('%s before the page is gone drops the vote that was kept', async (how) => {
    const held = heldStore();
    const { root, panel } = leaving({}, { held });
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Continue with Google');
    expect(held.value).toEqual(VOTE);
    if (how === 'Escape') root.querySelector('dialog')!.dispatchEvent(new Event('cancel', { cancelable: true }));
    else await click(root, how);
    expect(held.value).toBeNull();
  });

  test.each<[string, (flow: VoteFlow) => void]>([
    ['the Menu', (flow) => flow.menu()],
    ['Report a problem', (flow) => flow.report()],
    ['Sign in', (flow) => flow.signIn()],
  ])('%s, opened before the page is gone, drops the vote that was kept', async (_, opens) => {
    const held = heldStore();
    const { root, panel, flow } = leaving({}, { held });
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Continue with Google');
    expect(held.value).toEqual(VOTE);
    opens(flow);
    expect(held.value).toBeNull();
  });

  test('a vote sent while the page is leaving is not kept for the load after', async () => {
    const held = heldStore(VOTE as HeldVote);
    let back!: (user: AuthUser) => void;
    const { root, panel, calls, flow } = leaving({}, { held, redirected: () => new Promise((r) => (back = r)) });
    await openResult(root, panel);
    void flow.resumeRedirect();
    await click(root, 'Fake');
    await click(root, 'Continue with Google');
    expect(held.value).toEqual({ postId: f.ids.b, vote: 'fake' });
    back({ uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' });
    await settle();
    await settle();
    expect(calls).toEqual([`vote ${f.ids.b} fake null`]);
    expect(held.value).toBeNull();
  });

  describe('because the popup was blocked, known late', () => {
    /** As the website's port: the popup is refused once `block` is called, then `beforeLeave` runs and the page leaves. */
    function blocked(agreed: string | null = '1') {
      const held = heldStore();
      const s = setup({}, undefined, undefined, { agreed, held });
      let refuse!: () => void;
      const popup = new Promise<void>((r) => (refuse = r));
      const left = vi.fn();
      const google = vi.spyOn(s.auth, 'signInWithGoogle').mockImplementation(async (beforeLeave) => {
        await popup;
        beforeLeave?.();
        left();
        return new Promise<never>(() => {});
      });
      return { ...s, held, left, google, block: async () => (refuse(), await settle(), settle()) };
    }

    test.each([
      ['the sheet still open', '1'],
      ['the notice agreed to on the way', null],
    ])('%s: the page leaves, and the vote is kept', async (_, agreed) => {
      const { root, panel, flow, held, left, block } = blocked(agreed);
      await openResult(root, panel);
      await click(root, 'Real');
      await click(root, 'Continue with Google');
      if (!agreed) await click(root, 'Agree and continue');
      await block();
      expect(left).toHaveBeenCalledTimes(1);
      expect([held.value, flow.away]).toEqual([VOTE, true]);
    });

    test('another result shown meanwhile: the vote is kept for its own post', async () => {
      const { root, panel, held, block } = blocked();
      await openResult(root, panel);
      await click(root, 'Real');
      await click(root, 'Continue with Google');
      await panel.showResult(f.d13());
      await block();
      expect(held.value).toEqual(VOTE);
    });

    test('closed, with nothing open since: the page stays', async () => {
      const { root, panel, calls, flow, held, left, block } = blocked();
      await openResult(root, panel);
      await click(root, 'Real');
      await click(root, 'Continue with Google');
      await click(root, 'Close');
      const before = root.innerHTML;
      await block();
      expect(left).not.toHaveBeenCalled();
      expect([root.innerHTML, flow.away, held.value, calls]).toEqual([before, false, null, []]);
    });

    test('closed, with a report being written: the page stays, and its words', async () => {
      const { root, panel, flow, left, block } = blocked();
      await openResult(root, panel);
      flow.signIn();
      await click(root, 'Continue with Google');
      await click(root, 'Close');
      flow.report();
      const sheet = root.querySelector('dialog');
      const words = sheet!.querySelector('textarea')!;
      words.value = 'The score is wrong.';
      await block();
      expect(left).not.toHaveBeenCalled();
      expect(flow.away).toBe(false);
      expect(root.querySelector('dialog')).toBe(sheet);
      expect(sheet!.querySelector('textarea')).toBe(words);
      expect(words.value).toBe('The score is wrong.');
    });

    test('closed, with a newer vote’s sheet open: the page stays, and that vote waits there', async () => {
      const { root, panel, calls, flow, held, left, google, block } = blocked();
      await openResult(root, panel);
      await click(root, 'Real');
      await click(root, 'Continue with Google');
      await click(root, 'Close');
      await click(root, 'Fake');
      const sheet = root.querySelector('dialog');
      await block();
      expect(left).not.toHaveBeenCalled();
      expect([flow.away, held.value, calls]).toEqual([false, null, []]);
      expect(root.querySelector('dialog')).toBe(sheet);
      google.mockRestore();
      await click(root, 'Continue with Google');
      expect(calls).toEqual([`vote ${f.ids.b} fake mock-token-sample-google`]);
    });
  });

  test('the panel, which keeps none, signs in all the same', async () => {
    const { root, panel, google, fail } = leaving({}, { held: undefined });
    await openResult(root, panel);
    await click(root, 'Real');
    await click(root, 'Continue with Google');
    expect(google).toHaveBeenCalledTimes(1);
    await fail(new AuthError('failed'));
    expect(sheetTitle(root)).toBe('Couldn’t sign you in');
  });
});

describe('a full-page sign-in with Google (4.1.7): the page comes back', () => {
  const READER: AuthUser = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' };
  const VOTE = `vote ${f.ids.b} real mock-token-sample-google`;
  const READ = 'getPost mock-token-sample-google';
  const CANCELLED = 'Sign-in cancelled. Your vote wasn’t sent.';
  const real = (postId: string = f.ids.b) => heldStore({ postId, vote: 'real' });
  const votesIn = (calls: string[]) => calls.filter((c) => c.startsWith('vote '));
  const turns = async () => {
    for (let i = 0; i < 6; i++) await settle();
  };

  /** A page that has just loaded; `back` and `refuse` are the redirect's answer, and then the reader is signed in. */
  function load(extra: Extra = {}, options: FakeOptions = {}, voteError?: ApiError) {
    let answer!: (user: AuthUser | null) => void;
    let refuse!: (e: unknown) => void;
    const redirected = new Promise<AuthUser | null>((resolve, reject) => ((answer = resolve), (refuse = reject)));
    const s = setup(options, voteError, undefined, { shown: true, redirected: () => redirected, ...extra });
    void s.flow.resumeRedirect();
    return {
      ...s,
      back: async (user: AuthUser | null = READER) => {
        if (user) await s.auth.signInWithGoogle();
        answer(user);
        await turns();
      },
      refuse: async (code: 'cancelled' | 'failed') => (refuse(new AuthError(code)), turns()),
    };
  }

  test('with the vote’s result open: the agreement is recorded, the vote sent once, and nothing is kept', async () => {
    const held = real();
    const { root, panel, calls, consents, back } = load({ held, agreed: '1' });
    expect(held.value).toBeNull();
    await openResult(root, panel);
    expect(calls).toEqual([]);
    await back();
    expect(consents).toEqual(['1']);
    expect(calls).toEqual([VOTE]);
    expect(root.textContent).toContain('You voted Real.');
    expect(sheetTitle(root)).toBeNull();
  });

  test('before the result is shown: the vote waits for the first one', async () => {
    const { root, panel, calls, consents, back } = load({ held: real(), agreed: '1' });
    await back();
    expect([calls, consents]).toEqual([[], ['1']]);
    await openResult(root, panel);
    await turns();
    expect(calls).toEqual([VOTE]);
    expect(root.textContent).toContain('You voted Real.');
    await panel.showResult(f.b13());
    await turns();
    expect(votesIn(calls)).toHaveLength(1);
  });

  test('a host that says so with no result open ends no wait: the vote is still sent with the first one', async () => {
    const { root, panel, calls, flow, back } = load({ held: real() });
    await back();
    flow.resultShown();
    await turns();
    await openResult(root, panel);
    await turns();
    expect(calls).toEqual([VOTE]);
  });

  test('an account that has not agreed sees the notice, the vote held', async () => {
    const { root, panel, calls, back } = load({ held: real(), me: notAgreed });
    await openResult(root, panel);
    await back();
    expect(sheetTitle(root)).toBe('Before you sign up');
    expect(calls).toEqual([]);
    await click(root, 'Agree and continue');
    expect(calls).toEqual([VOTE]);
  });

  test('with the email not verified, the vote waits for it', async () => {
    const { root, panel, calls, back } = load({ held: real() });
    await openResult(root, panel);
    await back({ ...READER, emailVerified: false });
    expect(sheetTitle(root)).toBe('Verify your email');
    expect(root.textContent).toContain('Your vote for Real counts once your email is verified.');
    expect(calls).toEqual([]);
  });

  describe('is sent once, whatever comes first', () => {
    beforeEach(() => vi.useFakeTimers());
    afterEach(() => vi.useRealTimers());

    const orders = ['redirect', 'state', 'result'].flatMap((a, _, all) => all.filter((b) => b !== a).map((b) => [a, b, all.find((c) => c !== a && c !== b)!]));
    test.each(orders)('%s, %s, %s', async (...order) => {
      const at = (what: string) => (order.indexOf(what) + 1) * 100;
      const held = real();
      const { root, panel, calls, flow } = setup({ user: READER, late: at('state') }, undefined, undefined, {
        shown: true,
        held,
        agreed: '1',
        redirected: () => new Promise((r) => setTimeout(() => r(READER), at('redirect'))),
      });
      void flow.resumeRedirect();
      setTimeout(() => void panel.showResult(f.b13()), at('result'));
      await vi.advanceTimersByTimeAsync(STATE_WAIT_MS * 2);
      expect(votesIn(calls)).toHaveLength(1);
      expect(root.textContent).toContain('You voted Real.');
      await panel.showResult(f.b13());
      await vi.advanceTimersByTimeAsync(STATE_WAIT_MS);
      expect(votesIn(calls)).toHaveLength(1);
      expect(held.value).toBeNull();
    });
  });

  test.each([
    ['after', true],
    ['before', false],
  ])('the read with the token answering %s the vote leaves the vote’s answer on the page', async (_, after) => {
    vi.useFakeTimers();
    let read!: () => void;
    let voted!: () => void;
    const { root, panel, calls, flow } = setup({ user: READER, late: 100 }, undefined, undefined, {
      shown: true,
      held: real(),
      postAnswers: new Promise((r) => (read = r)),
      voteAnswers: new Promise((r) => (voted = r)),
      redirected: () => new Promise((r) => setTimeout(() => r(READER), 200)),
    });
    void flow.resumeRedirect();
    await openResult(root, panel);
    await vi.advanceTimersByTimeAsync(300);
    expect(calls).toEqual([READ, VOTE]);
    (after ? voted : read)();
    await vi.advanceTimersByTimeAsync(0);
    (after ? read : voted)();
    await vi.advanceTimersByTimeAsync(0);
    vi.useRealTimers();
    expect(votesIn(calls)).toHaveLength(1);
    expect(root.textContent).toContain('You voted Real.');
  });

  test.each([
    ['of another post', real(f.ids.d)],
    ['that was none', heldStore()],
  ])('a vote %s is not sent: the agreement is recorded and the result read again', async (_, held) => {
    const { root, panel, calls, consents, back } = load({ held, agreed: '1' });
    await openResult(root, panel);
    await back();
    expect(consents).toEqual(['1']);
    expect(calls).toEqual([READ]);
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
    expect(held.value).toBeNull();
  });

  test('a vote of another post is not sent when the first result shown is not its own, nor when its own is shown later', async () => {
    const { root, panel, calls, back } = load({ held: real(f.ids.d) });
    await back();
    await openResult(root, panel);
    await turns();
    await panel.showResult(f.d13());
    await turns();
    expect(calls).toEqual([READ]);
  });

  test('signed in from the header before the result is shown: the first result shown is read again with the token', async () => {
    const { panel, calls, back } = load({ held: heldStore() });
    await back();
    expect(calls).toEqual([]);
    await panel.showResult(f.b13());
    await turns();
    expect(calls).toEqual([READ]);
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
  });

  test('back without a vote: the read asked for then is dropped when a vote has been answered meanwhile', async () => {
    let read!: () => void;
    const { root, panel, calls, back } = load({ held: heldStore(), postAnswers: new Promise((r) => (read = r)) });
    await openResult(root, panel);
    await back();
    await click(root, 'Real');
    expect(calls).toEqual([READ, VOTE]);
    read();
    await turns();
    expect(root.textContent).toContain('You voted Real.');
    expect(root.querySelector('.ct-vote')).toBeNull();
  });

  describe('a newer tap wins over the vote that came back', () => {
    test('signed out: the newer vote is sent when the sign-in is known, and its sheet closes', async () => {
      const { root, panel, calls, back } = load({ held: real(), agreed: '1' });
      await openResult(root, panel);
      await click(root, 'Fake');
      expect(sheetTitle(root)).toBe('Sign in to vote');
      await back();
      expect(sheetTitle(root)).toBeNull();
      expect(calls).toEqual([VOTE.replace('real', 'fake')]);
    });

    test('closed again: neither is sent', async () => {
      const { root, panel, calls, back } = load({ held: real() });
      await openResult(root, panel);
      await click(root, 'Fake');
      await click(root, 'Close');
      await back();
      expect(votesIn(calls)).toEqual([]);
    });

    test('signed in, the state known first: the newer one alone, and the result isn’t read beside it', async () => {
      let voted!: () => void;
      const { root, panel, calls, back } = load({ held: real(), voteAnswers: new Promise((r) => (voted = r)) }, { user: READER });
      await openResult(root, panel);
      await click(root, 'Fake');
      expect(calls).toEqual([VOTE.replace('real', 'fake')]);
      await back();
      expect(calls).toEqual([VOTE.replace('real', 'fake')]);
      voted();
      await turns();
      expect(calls).toEqual([VOTE.replace('real', 'fake')]);
      expect(root.textContent).toContain('You voted');
    });

    test('and nobody came back: no cancelled line', async () => {
      const { root, panel, back } = load({ held: real() });
      await openResult(root, panel);
      await click(root, 'Fake');
      await back(null);
      await click(root, 'Close');
      expect(root.textContent).not.toContain(CANCELLED);
    });

    test('and the sign-in failed: the newer tap’s sheet stays', async () => {
      const { root, panel, refuse } = load({ held: real() });
      await openResult(root, panel);
      await click(root, 'Fake');
      await refuse('failed');
      expect(sheetTitle(root)).toBe('Sign in to vote');
    });
  });

  describe('a sheet opened meanwhile stays', () => {
    test('and the vote is sent, its answer drawn when the sheet closes', async () => {
      const { root, panel, calls, flow, back } = load({ held: real() });
      await openResult(root, panel);
      flow.report();
      await back();
      expect(sheetTitle(root)).toBe('Report a problem');
      expect(calls).toEqual([VOTE]);
      expect(root.textContent).not.toContain('You voted Real.');
      await click(root, 'Close');
      expect(root.textContent).toContain('You voted Real.');
    });

    test('unless a result has been drawn over it: then no sheet is open, and an unverified email is asked for', async () => {
      const { root, panel, calls, flow, back } = load({ held: real() });
      await openResult(root, panel);
      flow.report();
      await panel.showResult(f.b13());
      expect(sheetTitle(root)).toBeNull();
      await back({ ...READER, emailVerified: false });
      expect(sheetTitle(root)).toBe('Verify your email');
      expect(calls).toEqual([]);
    });

    test('and without a vote the result read again is drawn when it closes', async () => {
      const { root, panel, calls, flow, back } = load({ held: heldStore() });
      await openResult(root, panel);
      flow.report();
      await back();
      expect(sheetTitle(root)).toBe('Report a problem');
      expect(calls).toEqual([READ]);
      await click(root, 'Close');
      expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
    });

    test('and a failure with the vote comes when it closes, with the vote held again by Try again', async () => {
      const held = real();
      const { root, panel, auth, flow, refuse } = load({ held, agreed: '1' });
      await openResult(root, panel);
      flow.report();
      await refuse('failed');
      expect(sheetTitle(root)).toBe('Report a problem');
      await click(root, 'Close');
      expect(sheetTitle(root)).toBe('Couldn’t sign you in');
      vi.spyOn(auth, 'signInWithGoogle').mockImplementation((beforeLeave) => (beforeLeave?.(), new Promise(() => {})));
      await click(root, 'Try again');
      expect(held.value).toEqual({ postId: f.ids.b, vote: 'real' });
    });

    test('and so when that sheet was a sign-in by popup, called off', async () => {
      const held = real();
      const { root, panel, auth, flow, refuse } = load({ held, agreed: '1' }, { google: 'cancelled' });
      await openResult(root, panel);
      flow.signIn();
      await refuse('failed');
      expect(sheetTitle(root)).toBe('Sign in');
      await click(root, 'Continue with Google');
      expect(sheetTitle(root)).toBe('Couldn’t sign you in');
      vi.spyOn(auth, 'signInWithGoogle').mockImplementation((beforeLeave) => (beforeLeave?.(), new Promise(() => {})));
      await click(root, 'Try again');
      expect(held.value).toEqual({ postId: f.ids.b, vote: 'real' });
    });

    test.each([
      ['Google', 'sample-google'],
      ['email', 'sample-email'],
    ])('and when that sheet signs in, with %s, the vote is sent and no failure shown', async (how, uid) => {
      const { root, panel, calls, flow, refuse } = load({ held: real(), agreed: '1' });
      await openResult(root, panel);
      flow.signIn();
      await refuse('failed');
      if (how === 'Google') await click(root, 'Continue with Google');
      else {
        await click(root, 'Use email');
        root.querySelector<HTMLInputElement>('#email')!.value = 'sample.reader@example.com';
        root.querySelector<HTMLInputElement>('#password')!.value = 'samplepassword';
        root.querySelector<HTMLFormElement>('dialog form')!.requestSubmit();
      }
      await turns();
      expect(sheetTitle(root)).toBeNull();
      expect(calls).toEqual([VOTE.replace('sample-google', uid)]);
      expect(root.textContent).toContain('You voted Real.');
    });

    describe('and, closed while GET /me is out, leaves the vote to the notice', () => {
      async function noticed(sheet: 'report' | 'menu') {
        let answer!: () => void;
        const account = new Promise<void>((r) => (answer = r));
        const s = load({ held: real(), me: () => account.then(notAgreed) });
        await openResult(s.root, s.panel);
        s.flow.report();
        await s.back();
        if (sheet === 'menu') s.flow.menu();
        await click(s.root, 'Close');
        answer();
        await turns();
        expect(sheetTitle(s.root)).toBe('Before you sign up');
        expect(s.calls).toEqual([]);
        return s;
      }

      test.each(['report', 'menu'] as const)('%s: agreed to, it is sent', async (sheet) => {
        const { root, calls } = await noticed(sheet);
        await click(root, 'Agree and continue');
        expect(calls).toEqual([VOTE]);
        expect(root.textContent).toContain('You voted Real.');
      });

      test('not agreed to, it is dropped', async () => {
        const { root, calls } = await noticed('report');
        await click(root, 'Not now');
        await turns();
        expect([sheetTitle(root), calls]).toEqual([null, []]);
      });
    });

    test('and a failure without one shows nothing', async () => {
      const { root, panel, flow, refuse } = load({ held: heldStore() });
      await openResult(root, panel);
      flow.report();
      await refuse('failed');
      await click(root, 'Close');
      expect(sheetTitle(root)).toBeNull();
    });
  });

  describe.each<[string, (s: ReturnType<typeof load>) => Promise<unknown>]>([
    ['without signing in', (s) => s.back(null)],
    ['cancelled', (s) => s.refuse('cancelled')],
  ])('%s', (_, end) => {
    test('with a vote: the cancelled line, and nothing sent', async () => {
      const held = real();
      const s = load({ held });
      await openResult(s.root, s.panel);
      await end(s);
      expect(s.root.textContent).toContain(CANCELLED);
      expect([s.calls, s.consents, held.value, sheetTitle(s.root)]).toEqual([[], [], null, null]);
    });

    test('before the result is shown: the line waits for it', async () => {
      const s = load({ held: real() });
      await end(s);
      await openResult(s.root, s.panel);
      await turns();
      expect(s.root.textContent).toContain(CANCELLED);
    });

    test('under a dialog of the host (22e): the line waits for it to close', async () => {
      const hostDialog = { open: true };
      const s = load({ held: real(), hostDialog });
      await openResult(s.root, s.panel);
      await end(s);
      expect(s.root.textContent).not.toContain(CANCELLED);
      hostDialog.open = false;
      s.flow.hostDialogClosed();
      expect(s.root.textContent).toContain(CANCELLED);
    });

    test.each([
      ['a vote for another post', real(f.ids.d)],
      ['no vote', heldStore()],
    ])('with %s: nothing', async (__, held) => {
      const s = load({ held });
      await openResult(s.root, s.panel);
      const before = s.root.innerHTML;
      await end(s);
      expect(s.root.innerHTML).toBe(before);
      expect(s.calls).toEqual([]);
    });
  });

  describe('with a failure', () => {
    test('14e with the vote, which Try again holds again', async () => {
      const held = real();
      const { root, panel, calls, auth, refuse } = load({ held, agreed: '1' });
      await openResult(root, panel);
      await refuse('failed');
      expect(sheetTitle(root)).toBe('Couldn’t sign you in');
      expect(root.textContent).toContain('Your vote for Real hasn’t been sent.');
      expect(held.value).toBeNull();
      vi.spyOn(auth, 'signInWithGoogle').mockImplementation((beforeLeave) => (beforeLeave?.(), new Promise(() => {})));
      await click(root, 'Try again');
      expect(held.value).toEqual({ postId: f.ids.b, vote: 'real' });
      expect(calls).toEqual([]);
    });

    test('before the result is shown: 14e waits for it', async () => {
      const { root, panel, refuse } = load({ held: real() });
      await refuse('failed');
      expect(sheetTitle(root)).toBeNull();
      await openResult(root, panel);
      await turns();
      expect(root.textContent).toContain('Your vote for Real hasn’t been sent.');
    });

    test('without a vote: 14e at once, without one', async () => {
      const { root, refuse } = load({ held: heldStore() });
      await refuse('failed');
      expect(sheetTitle(root)).toBe('Couldn’t sign you in');
      expect(root.textContent).not.toContain('Your vote');
    });

    test('an error of any other kind is a failure too', async () => {
      const { root, flow } = setup({}, undefined, undefined, { held: heldStore(), redirected: () => Promise.reject(new Error('x')) });
      await flow.resumeRedirect();
      expect(sheetTitle(root)).toBe('Couldn’t sign you in');
    });

    test('with a vote for another post: 14e without it', async () => {
      const { root, panel, refuse } = load({ held: real(f.ids.d) });
      await openResult(root, panel);
      await refuse('failed');
      expect(sheetTitle(root)).toBe('Couldn’t sign you in');
      expect(root.textContent).not.toContain('Your vote for');
    });
  });

  describe('on a page that shows no result', () => {
    test('a vote is dropped, the agreement recorded', async () => {
      const held = real();
      const { calls, consents, flow } = setup({}, undefined, undefined, { held, agreed: '1', redirected: async () => READER });
      void flow.resumeRedirect(false);
      expect(held.value).toBeNull();
      await turns();
      expect([calls, consents]).toEqual([[], ['1']]);
    });

    test('a failure is 14e without the vote', async () => {
      const { root, flow } = setup({}, undefined, undefined, { held: real(), redirected: () => Promise.reject(new AuthError('failed')) });
      await flow.resumeRedirect(false);
      expect(sheetTitle(root)).toBe('Couldn’t sign you in');
      expect(root.textContent).not.toContain('Your vote');
    });
  });

  test('an app without a full-page sign-in, as the panel, has nothing to end', async () => {
    const { root, panel, calls, flow } = setup({ user: READER }, undefined, undefined, { redirected: null });
    await openResult(root, panel);
    const before = root.innerHTML;
    await flow.resumeRedirect();
    await turns();
    expect([root.innerHTML, calls]).toEqual([before, []]);
  });
});

// A check takes seconds, and the panel's header stays: a sheet opened meanwhile is not taken away by the check's answer.
describe('a sheet opened while a check runs', () => {
  const READER = { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' as const };
  const VERDICT = 'Trust Index 51 out of 100: Uncertain';
  const VERDICT_A = 'Trust Index 10 out of 100: Fake';
  const menuButton = (root: Element) => root.querySelector<HTMLElement>('[aria-label="Menu"]')!;

  /** Sample B is being checked; `answer` and `refuse` end it. */
  function checking(options: FakeOptions = {}, extra: Extra = {}) {
    const checks: { answer(result?: Result): void; refuse(error: unknown): void }[] = [];
    const s = setup(options, undefined, undefined, {
      checks: () => new Promise((resolve, reject) => checks.push({ answer: (result = f.b13()) => resolve(result), refuse: reject })),
      shown: true,
      ...extra,
    });
    const run = (url: string) => void s.panel.run({ request: { url }, draft: { handle: null, date: null, text: url, pasted: false } });
    run(f.urls.b);
    expect(s.panel.current.kind).toBe('checking');
    return { ...s, checks, run };
  }

  /** The Menu's button with the focus, as a click leaves it, and the Menu open. */
  async function openMenu(root: Element) {
    menuButton(root).focus();
    await click(root, 'Menu');
    expect(sheetTitle(root)).toBe('Menu');
    expect(menuButton(root).getAttribute('aria-expanded')).toBe('true');
  }

  test('stays with what was typed in it when the result comes, and the result is there when it closes', async () => {
    const { root, panel, checks } = checking();
    await openMenu(root);
    await click(root, 'Sign in');
    await click(root, 'Use email');
    const sheet = root.querySelector('dialog')!;
    const password = sheet.querySelector<HTMLInputElement>('#password')!;
    sheet.querySelector<HTMLInputElement>('#email')!.value = 'sample.reader@example.com';
    password.value = 'samplepass';
    password.focus();
    checks[0]!.answer();
    await settle();
    expect(root.querySelector('dialog')).toBe(sheet);
    expect(sheet.open).toBe(true);
    expect(document.activeElement).toBe(password);
    expect([sheet.querySelector<HTMLInputElement>('#email')!.value, password.value]).toEqual(['sample.reader@example.com', 'samplepass']);
    expect(panel.currentResult).toBeNull();
    sheet.dispatchEvent(new Event('cancel', { cancelable: true }));
    expect(sheetTitle(root)).toBeNull();
    expect(root.querySelector('#verdict-title')?.textContent).toBe(VERDICT);
    // The Menu's button of the result stands where the one that opened the sheet was.
    expect(document.activeElement).toBe(menuButton(root));
    expect(menuButton(root).getAttribute('aria-expanded')).toBe('false');
    // Drawn once: the next sheet that closes draws nothing.
    const drawn = root.firstElementChild;
    await openMenu(root);
    await click(root, 'Close');
    expect(root.firstElementChild).toBe(drawn);
    expect(menuButton(root).getAttribute('aria-expanded')).toBe('false');
  });

  test.each<[string, unknown, string]>([
    ['busy (20)', new ApiError(503, 'service_unavailable'), 'CrowdTrust is busy right now. Your text is kept. Try again in a moment.'],
    ['a link that can’t be read (04)', new ApiError(422, 'post_unreadable', 'deleted'), 'It may have been deleted.'],
  ])('so it does when the check ends in an error: %s', async (_, error, drawn) => {
    const { root, checks } = checking();
    await openMenu(root);
    checks[0]!.refuse(error);
    await settle();
    expect(sheetTitle(root)).toBe('Menu');
    expect(root.textContent).not.toContain(drawn);
    await click(root, 'Close');
    expect(sheetTitle(root)).toBeNull();
    expect(root.textContent).toContain(drawn);
    expect(document.activeElement).toBe(menuButton(root));
  });

  test('with no sheet open the answer is drawn at once; one closed before it comes waits for nothing', async () => {
    const { root, checks } = checking();
    await openMenu(root);
    await click(root, 'Close');
    expect(document.activeElement).toBe(menuButton(root));
    checks[0]!.answer();
    await settle();
    expect(root.querySelector('#verdict-title')?.textContent).toBe(VERDICT);
  });

  test('signed in there after the answer has come: the result is drawn, and read again with the token, once', async () => {
    const { root, panel, calls, checks } = checking({}, { agreed: '1' });
    await openMenu(root);
    await click(root, 'Sign in');
    checks[0]!.answer();
    await settle();
    expect(calls).toEqual([]);
    await click(root, 'Continue with Google');
    expect(sheetTitle(root)).toBeNull();
    expect(root.querySelector('#verdict-title')?.textContent).toBe(VERDICT);
    expect(calls).toEqual(['getPost mock-token-sample-google']);
    expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
  });

  describe('a sign-in or a sign-out while the check is out', () => {
    test('signed in before the answer: it was asked for without the token, so the result is read again with it, once', async () => {
      const { root, panel, calls, checks } = checking({}, { agreed: '1' });
      await openMenu(root);
      await click(root, 'Sign in');
      await click(root, 'Continue with Google');
      expect(calls).toEqual([]);
      checks[0]!.answer();
      await settle();
      await settle();
      expect(calls).toEqual(['getPost mock-token-sample-google']);
      expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
      await panel.showResult(f.a13());
      await settle();
      expect(calls).toHaveLength(1);
    });

    test('signed in while its answer waits under another sheet: the same', async () => {
      let agree!: () => void;
      const { root, panel, calls, checks, api } = checking({}, { agreed: '1' });
      vi.spyOn(api, 'recordConsent').mockImplementation(() => new Promise((r) => (agree = () => r({ privacy_notice_version: '1' } as never))));
      await openMenu(root);
      await click(root, 'Sign in');
      await click(root, 'Continue with Google');
      root.querySelector('dialog')!.dispatchEvent(new Event('cancel', { cancelable: true }));
      await openMenu(root);
      checks[0]!.answer();
      await settle();
      agree();
      await settle();
      expect(sheetTitle(root)).toBe('Menu');
      expect(calls).toEqual([]);
      await click(root, 'Close');
      expect(calls).toEqual(['getPost mock-token-sample-google']);
      expect(panel.currentResult?.crowd).toEqual(f.b13(true).crowd);
    });

    test('signed out before the answer: the result is read again without the token', async () => {
      const { root, calls, checks } = checking({ user: READER });
      await openMenu(root);
      await click(root, 'Account');
      await click(root, 'Sign out');
      expect(calls).toEqual([]);
      checks[0]!.answer();
      await settle();
      await settle();
      expect(calls).toEqual(['getPost null']);
    });

    test('signed in with no check out: the next result, asked for with the token, is not read again', async () => {
      const { root, panel, calls, checks, run } = checking({}, { agreed: '1' });
      checks[0]!.answer();
      await settle();
      panel.newCheck();
      await openMenu(root);
      await click(root, 'Sign in');
      await click(root, 'Continue with Google');
      run(f.urls.a);
      checks[1]!.answer(f.a13());
      await settle();
      await settle();
      expect(panel.currentResult?.post.post_id).toBe(f.ids.a);
      expect(calls).toEqual([]);
    });
  });

  test('Account from that Menu opens over the result, which Back gives', async () => {
    const { root, panel, checks } = checking({ user: READER });
    await openMenu(root);
    checks[0]!.answer();
    await settle();
    await click(root, 'Account');
    expect(panel.current.kind).toBe('account');
    await click(root, 'Back');
    expect(root.querySelector('#verdict-title')?.textContent).toBe(VERDICT);
  });

  test('Delete account over the account page stays too, and Cancel gives the result', async () => {
    const { root, panel, checks } = checking({ user: READER });
    await openMenu(root);
    await click(root, 'Account');
    await click(root, 'Delete account');
    checks[0]!.answer();
    await settle();
    expect(sheetTitle(root)).toBe('Delete your account?');
    expect(panel.current.kind).toBe('account');
    await click(root, 'Cancel');
    expect(root.querySelector('#verdict-title')?.textContent).toBe(VERDICT);
  });

  test('a sheet that the account page’s own redraw takes away keeps no answer back', async () => {
    const { root, panel, auth, checks } = checking({ user: READER });
    let out!: () => void;
    vi.spyOn(auth, 'signOut').mockImplementation(() => new Promise((r) => (out = r)));
    await openMenu(root);
    await click(root, 'Account');
    await click(root, 'Sign out');
    await click(root, 'Delete account');
    checks[0]!.answer();
    await settle();
    expect(sheetTitle(root)).toBe('Delete your account?');
    out();
    await settle();
    expect(sheetTitle(root)).toBeNull();
    expect(panel.current.kind).toBe('result');
  });

  test('a sign-out that ends after the reader has left the account page leaves the sheet opened since', async () => {
    const { root, panel, auth, checks } = checking({ user: READER });
    let out!: () => void;
    vi.spyOn(auth, 'signOut').mockImplementation(() => new Promise((r) => (out = r)));
    await openMenu(root);
    await click(root, 'Account');
    await click(root, 'Sign out');
    await click(root, 'Back');
    await openMenu(root);
    checks[0]!.answer();
    await settle();
    out();
    await settle();
    expect(sheetTitle(root)).toBe('Menu');
    await click(root, 'Close');
    expect(panel.current.kind).toBe('result');
  });

  test('an account deleted over an answer that waits: the box, and nothing counts as seen (13)', async () => {
    const set = vi.fn(async () => {});
    const { root, panel, checks } = checking({ user: READER }, { lastSeen: { get: async () => null, set } });
    await openMenu(root);
    await click(root, 'Account');
    await click(root, 'Delete account');
    checks[0]!.answer();
    await settle();
    await click(root, 'Delete account');
    expect(sheetTitle(root)).toBeNull();
    expect(panel.current.kind).toBe('start');
    expect(document.activeElement).toBe(root.querySelector('#paste'));
    expect(set).not.toHaveBeenCalled();
  });

  test('another check takes it away, as the reader asked for that post: the answer that waited is not drawn, then or later', async () => {
    const { root, checks, run } = checking();
    await openMenu(root);
    checks[0]!.answer();
    await settle();
    run(f.urls.a);
    expect(sheetTitle(root)).toBeNull();
    await openMenu(root);
    await click(root, 'Close');
    expect(root.querySelector('h1')?.textContent).toBe('Checking this post…');
    checks[1]!.answer(f.a13());
    await settle();
    expect(root.querySelector('#verdict-title')?.textContent).toBe(VERDICT_A);
    await openMenu(root);
    await click(root, 'Close');
    expect(root.querySelector('#verdict-title')?.textContent).toBe(VERDICT_A);
  });

  test('a vote’s answer that comes after the same post’s newer result, under the Menu, is drawn on it', async () => {
    let voted!: () => void;
    const { root, checks, run } = checking({ user: READER }, { voteAnswers: new Promise((r) => (voted = r)) });
    checks[0]!.answer(f.b13(true));
    await settle();
    await click(root, 'Real');
    run(f.urls.b);
    await openMenu(root);
    // Read before the vote was counted.
    checks[1]!.answer(f.b13(true));
    await settle();
    voted();
    await settle();
    await settle();
    await click(root, 'Close');
    expect(root.textContent).toContain('You voted Real.');
  });

  test('a vote’s answer kept for the post before is not drawn over it', async () => {
    let voted!: () => void;
    const { root, panel, checks, run } = checking({ user: READER }, { voteAnswers: new Promise((r) => (voted = r)) });
    checks[0]!.answer();
    await settle();
    await click(root, 'Real');
    run(f.urls.a);
    await openMenu(root);
    voted();
    await settle();
    await settle();
    checks[1]!.answer(f.a13());
    await settle();
    expect(sheetTitle(root)).toBe('Menu');
    await click(root, 'Close');
    expect(root.querySelector('#verdict-title')?.textContent).toBe(VERDICT_A);
    expect(panel.currentResult?.post.post_id).toBe(f.ids.a);
  });
});

// The reader has closed the sheet of a sign-in, or gone on to another one, when it ends.
describe('a sign-in that ends after its sheet', () => {
  /** Signing in with Google from the Menu, in a window that is open until it is closed, ended or fails. */
  async function signingIn() {
    const s = setup({}, undefined, undefined, { agreed: '1' });
    let end!: () => void;
    let refuse!: (code: 'cancelled' | 'failed') => void;
    const signIn = s.auth.signInWithGoogle.bind(s.auth);
    vi.spyOn(s.auth, 'signInWithGoogle').mockImplementation(async () => {
      await new Promise<void>((resolve, reject) => {
        end = resolve;
        refuse = (code) => reject(new AuthError(code));
      });
      return signIn();
    });
    await openResult(s.root, s.panel);
    s.root.querySelector<HTMLElement>('[aria-label="Menu"]')!.focus();
    await click(s.root, 'Menu');
    await click(s.root, 'Sign in');
    await click(s.root, 'Continue with Google');
    const settled = async (how: () => void) => (how(), await settle(), settle());
    return { ...s, ends: () => settled(end), fails: (code: 'cancelled' | 'failed') => settled(() => refuse(code)) };
  }
  const escape = (root: Element) => root.querySelector('dialog')!.dispatchEvent(new Event('cancel', { cancelable: true }));

  test.each<[string, (s: Awaited<ReturnType<typeof signingIn>>) => Promise<unknown>]>([
    ['signed in', (s) => s.ends()],
    ['cancelled', (s) => s.fails('cancelled')],
  ])('%s: the focus stays in the box the reader types in', async (_, ending) => {
    const s = await signingIn();
    escape(s.root);
    s.panel.newCheck();
    const box = s.root.querySelector('#paste');
    expect(document.activeElement).toBe(box);
    await ending(s);
    expect(sheetTitle(s.root)).toBeNull();
    expect(document.activeElement).toBe(box);
  });

  test.each(['cancelled', 'failed'] as const)('%s: a report being written stays, with its words', async (code) => {
    const s = await signingIn();
    escape(s.root);
    s.flow.report();
    s.root.querySelector<HTMLTextAreaElement>('dialog textarea')!.value = 'The date looks wrong.';
    await s.fails(code);
    expect(sheetTitle(s.root)).toBe('Report a problem');
    expect(s.root.querySelector<HTMLTextAreaElement>('dialog textarea')?.value).toBe('The date looks wrong.');
  });

  test('cancelled: a newer vote waits on in its own sheet', async () => {
    const s = await signingIn();
    escape(s.root);
    await click(s.root, 'Real');
    expect(sheetTitle(s.root)).toBe('Sign in to vote');
    await s.fails('cancelled');
    expect(sheetTitle(s.root)).toBe('Sign in to vote');
    expect(s.root.textContent).not.toContain('Sign-in cancelled.');
    vi.mocked(s.auth.signInWithGoogle).mockRestore();
    await click(s.root, 'Continue with Google');
    expect(s.calls).toEqual([`vote ${f.ids.b} real mock-token-sample-google`]);
  });
});

test('a vote’s sheet closed over another post gives the focus to none of its buttons', async () => {
  // Signed in, the notice not agreed to yet: it comes before the vote (14b), late, over the post opened since.
  let me!: () => void;
  const { root, panel } = setup({ user: { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' } }, undefined, undefined, {
    me: () => new Promise((r) => (me = () => r({ ...f.user(), privacy_notice_version: null }))),
  });
  await openResult(root, panel);
  const real = () => Array.from(root.querySelectorAll<HTMLElement>('.ct-vote button')).find((b) => b.textContent === 'Real')!;
  real().focus();
  await click(root, 'Real');
  await panel.showResult(f.d13());
  me();
  await settle();
  expect(sheetTitle(root)).toBe('Before you sign up');
  expect(real().isConnected).toBe(true);
  await click(root, 'Not now');
  expect(sheetTitle(root)).toBeNull();
  expect(document.activeElement).not.toBe(real());
});

test('a Menu closed over a vote’s answer gives the focus to the Menu button drawn with it', async () => {
  let answer!: () => void;
  const { root, panel } = setup(
    { user: { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' } },
    undefined,
    undefined,
    { voteAnswers: new Promise((r) => (answer = r)) },
  );
  await openResult(root, panel);
  await click(root, 'Real');
  const before = root.querySelector<HTMLElement>('[aria-label="Menu"]')!;
  before.focus();
  await click(root, 'Menu');
  answer();
  await settle();
  await settle();
  await click(root, 'Close');
  expect(root.textContent).toContain('You voted Real.');
  expect(before.isConnected).toBe(false);
  expect(document.activeElement).toBe(root.querySelector('[aria-label="Menu"]'));
});
