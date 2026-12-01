import '@ui/tokens.css';
import '@ui/components.css';
import '@ui/js/ct.js';
import '@shared/styles/fixes.css';
import { createApi } from '@shared/api/client';
import { VoteFlow } from '@shared/auth/flow';
import type { FakeOptions } from '@shared/auth/fake';
import { startAuth, type AuthPort } from '@shared/auth/port';
import { config } from '@shared/config';
import { apiFeedback } from '@shared/feedback';
import { isXPost } from '@shared/model/input';
import { Panel, type CheckInput } from '@shared/panel/controller';
import { PENDING_KEY, type Message, type PagePost, type PendingCheck } from '../shared/messages';
import { chromeRecognitionFailures } from '../shared/recognition-failures';
import { clearDeviceData } from './device-data';
import { chromeLastSeen } from './last-seen';

let tabId: number | null = null;

/**
 * The fake sign-in's options. In tests, `google` picks how Google answers, `signed-in` starts the panel with a verified
 * reader, `late` delays the state as Firebase's arrives, and `broken` makes the start throw (tests/sign-in-state.spec.ts).
 */
function fakeOptions(): FakeOptions {
  if (import.meta.env.MODE !== 'test') return { google: 'ok' };
  const query = new URLSearchParams(location.search);
  return {
    google: (query.get('google') as FakeOptions['google'] | null) ?? 'ok',
    user: query.has('signed-in') ? { uid: 'sample-google', email: 'sample.reader@example.com', emailVerified: true, provider: 'google' } : undefined,
    late: Number(query.get('late')) || undefined,
    broken: query.has('broken'),
  };
}

// Firebase has the sign-in state a moment after the start: the panel does not wait for it, and the flow reads the open
// result again with the token once it is known. A start that throws leaves the panel working, signed out.
const auth: AuthPort = await startAuth(async () =>
  import.meta.env.VITE_AUTH_MODE === 'fake' ? (await import('@shared/auth/fake')).fakeAuth(fakeOptions()) : (await import('../auth/firebase')).extensionAuth(),
);
// The manifest's version changes exactly when a new version goes to the store (system design 4.1.3). The next request
// reports the posts Check with CrowdTrust failed to recognise (table 4.10, appendix B.13).
const api = createApi({
  baseUrl: config.apiBaseUrl,
  token: () => auth.token(),
  clientVersion: `extension-${chrome.runtime.getManifest().version}`,
  recognitionFailures: chromeRecognitionFailures(),
});
const web = (path: string) => new URL(path, config.webBaseUrl).href;

/**
 * The website's pages that the panel and its sheets link to: How it works, How your vote is weighted, and the privacy
 * policy (30), which the Menu (25), the privacy notice (14b) and the account page (19) open. Each opens in a new tab.
 */
const links = { howItWorks: web('how-it-works.html'), weighting: web('how-it-works.html#evidence'), privacy: web('privacy.html') };

const consent = {
  // The version of the notice the user agreed to; a value from before (`true`) is not a version, so the notice shows again.
  get: async () => {
    const { privacyAgreed } = await chrome.storage.local.get('privacyAgreed');
    return typeof privacyAgreed === 'string' ? privacyAgreed : null;
  },
  set: (version: string) => chrome.storage.local.set({ privacyAgreed: version }),
};

/** Was this explanation helpful? and Report a problem go to the API; the reader's own answer stays on this device (shared/src/feedback.ts). */
const feedback = apiFeedback(api, {
  get: async (key) => (await chrome.storage.local.get(key))[key],
  set: (key, value) => chrome.storage.local.set({ [key]: value }),
});

let flow: VoteFlow | null = null;
const panel = new Panel(document.body, {
  api,
  links,
  feedback,
  whenClear: (draw) => (flow ? flow.whenClear(draw) : draw()),
  onDrawn: () => flow?.pageDrawn(),
  onVote: (result, vote) => void flow?.start(result, vote),
  onMenu: () => flow?.menu(),
  onReport: () => flow?.report(),
  account: {
    myVotes: () => void flow?.account.myVotes(),
    signOut: () => void flow?.account.signOut(),
    delete: () => flow?.account.delete(),
    clearData: () => clearDeviceData(),
  },
  lastSeen: chromeLastSeen(),
  // The panel hands over every http(s) link clicked in it or in its sheets (the website's pages, Read the fact-check,
  // View record on Sepolia Etherscan), so each opens in a tab of its own.
  openExternal: (url) => void chrome.tabs.create({ url }),
  onResult: (result) => {
    if (result) flow?.resultShown();
    if (tabId === null) return;
    const score = result?.score ?? null;
    void chrome.runtime.sendMessage({ type: 'ct:band', tabId, band: score?.band ?? null, score: score?.trust_index ?? null } satisfies Message);
  },
});

flow = new VoteFlow({ panel, api, auth, consent, feedback, links: { howItWorks: links.howItWorks, privacy: links.privacy, privacyOpens: 'new_tab' } });

function inputFor(post: PagePost): CheckInput {
  return {
    request: post.page_text ? { url: post.url, page_text: post.page_text } : { url: post.url },
    draft: { handle: post.handle, date: post.date, text: post.page_text ?? post.url, pasted: false },
  };
}

function check(forTab: number, post: PagePost | null) {
  tabId = forTab;
  if (post?.url) void panel.run(inputFor(post));
  else panel.newCheck();
}

/** FR-CL-1: the toolbar icon on a post's page checks that post. */
async function checkActiveTab() {
  const forced = import.meta.env.MODE === 'test' ? Number(new URLSearchParams(location.search).get('tab')) : 0;
  const [tab] = forced ? [await chrome.tabs.get(forced)] : await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.id === undefined || !tab.url || !isXPost(tab.url)) return;
  const post: PagePost = await chrome.tabs
    .sendMessage(tab.id, { type: 'ct:read-post', at: 'page' } satisfies Message)
    .catch(() => null) ?? { url: tab.url, page_text: null, handle: null, date: null };
  check(tab.id, post);
}

async function takePending(): Promise<boolean> {
  const pending = (await chrome.storage.session.get(PENDING_KEY))[PENDING_KEY] as PendingCheck | undefined;
  if (!pending) return false;
  await chrome.storage.session.remove(PENDING_KEY);
  check(pending.tabId, pending.post.url ? pending.post : null);
  return true;
}

chrome.storage.session.onChanged.addListener((changes) => {
  if (changes[PENDING_KEY]?.newValue) void takePending();
});

void takePending().then(async (taken) => {
  if (!taken) await checkActiveTab();
});
