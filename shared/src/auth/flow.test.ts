import * as f from '../../mock/fixtures.ts';
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { User, Vote } from '../api/types';
import { Panel } from '../panel/controller';
import { renderSheet, type SheetHandlers, type SheetLinks } from '../ui/sheets';
import { fakeAuth, type FakeOptions } from './fake';
import { VoteFlow } from './flow';
import { STATE_WAIT_MS } from './port';

/** `agreed`: the notice version this browser remembers; `me`: what GET /me answers; `voteErrorOnce`: the first vote only fails. */
interface Extra {
  agreed?: string | null;
  me?: () => Promise<User>;
  voteErrorOnce?: boolean;
  consentError?: ApiError;
  /** The host tells the flow when a result is shown, as the website's result page and the panel do (`onResult`). */
  shown?: boolean;
  /** GET /posts/{id} answers only once this has settled. */
  postAnswers?: Promise<void>;
  /** POST /posts/{id}/vote answers only once this has settled. */
  voteAnswers?: Promise<void>;
  /** The host has dialogs of its own over the result, as the website's 22e and 22f: open while `open` is true. */
  hostDialog?: { open: boolean };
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
    onVote: (r, v) => void ref.flow!.start(r, v),
    onMenu: () => ref.flow!.menu(),
    onResult: (r) => void (r && extra.shown && ref.flow!.resultShown()),
    account: { myVotes: () => void ref.flow!.account.myVotes(), signOut: () => void ref.flow!.account.signOut(), delete: () => ref.flow!.account.delete() },
  });
  const hostDialog = extra.hostDialog;
  if (hostDialog) Object.assign(panel, { hostDialogOpen: () => hostDialog.open });
  ref.flow = new VoteFlow({ panel, api, auth, consent: { get: async () => agreed, set: async (version: string) => void (agreed = version) }, links });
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
