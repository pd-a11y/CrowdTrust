import { isXPost } from '@shared/model/input';
import { PENDING_KEY, type Message, type PagePost, type PendingCheck } from '../shared/messages';
import { chromeRecognitionFailures } from '../shared/recognition-failures';
import { showBand } from './icon';

const MENU_ID = 'check';
const X_PAGES = ['https://x.com/*', 'https://twitter.com/*'];
const recognitionFailures = chromeRecognitionFailures();

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: MENU_ID, title: 'Check with CrowdTrust', contexts: ['page', 'link', 'selection'], documentUrlPatterns: X_PAGES });
});

async function readPointed(tabId: number): Promise<PagePost | null> {
  try {
    return (await chrome.tabs.sendMessage(tabId, { type: 'ct:read-post', at: 'pointer' } satisfies Message)) ?? null;
  } catch {
    return null;
  }
}

/** FR-CL-1: right-click a post. The panel opens first, inside the user gesture. */
export async function onMenuClick(info: chrome.contextMenus.OnClickData, tab?: chrome.tabs.Tab) {
  if (info.menuItemId !== MENU_ID || tab?.id === undefined) return;
  const tabId = tab.id;
  const opened = chrome.sidePanel.open({ tabId }).catch(() => undefined);
  const link = info.linkUrl && isXPost(info.linkUrl) ? info.linkUrl : null;
  const post = (await readPointed(tabId)) ?? (link ? { url: link, page_text: null, handle: null, date: null } : null);
  await opened;
  await chrome.storage.session.set({ [PENDING_KEY]: { tabId, post: post ?? { url: '', page_text: null, handle: null, date: null }, at: Date.now() } satisfies PendingCheck });
  // Appendix B.13: no status link where the user pointed, so the panel opens at the paste box. Counted for the next
  // request to report (table 4.10); a count that can't be kept is lost, never an error in the menu.
  if (!post) await recognitionFailures.add().catch(() => undefined);
}

chrome.contextMenus.onClicked.addListener((info, tab) => void onMenuClick(info, tab));

chrome.runtime.onMessage.addListener((message: Message) => {
  if (message.type === 'ct:band') void showBand(message.tabId, message.band, message.score);
});

chrome.tabs.onUpdated.addListener((tabId, change) => {
  if (change.url) void showBand(tabId, null, null);
});

if (import.meta.env.MODE === 'test') Object.assign(globalThis, { crowdtrust: { onMenuClick } });
