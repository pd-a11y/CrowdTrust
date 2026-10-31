// Reads one post from X's page. X changes its markup often; selectors stay here.
import type { PagePost } from '../shared/messages';

const STATUS = /^\/([A-Za-z0-9_]+)\/status\/(\d+)/;
const MAX = 5000;

function statusLink(article: Element): HTMLAnchorElement | null {
  for (const a of article.querySelectorAll<HTMLAnchorElement>('a[href*="/status/"]')) {
    if (a.querySelector('time') && STATUS.test(new URL(a.href, location.href).pathname)) return a;
  }
  return null;
}

export function readArticle(article: Element): PagePost | null {
  const link = statusLink(article);
  if (!link) return null;
  const url = new URL(link.href, location.href);
  const [, handle, id] = STATUS.exec(url.pathname)!;
  const textEl = article.querySelector<HTMLElement>('[data-testid="tweetText"]');
  const raw = (textEl ?? (article as HTMLElement)).innerText ?? textEl?.textContent ?? '';
  const text = raw.replace(/\s+/g, ' ').trim().slice(0, MAX);
  return {
    url: `https://x.com/${handle}/status/${id}`,
    page_text: text || null,
    handle: handle ?? null,
    date: link.querySelector('time')?.getAttribute('datetime') ?? null,
  };
}

/** On a post's own page: the article for the post in the address bar. */
export function readPagePost(doc: Document): PagePost | null {
  const id = STATUS.exec(location.pathname)?.[2];
  if (!id) return null;
  const articles = Array.from(doc.querySelectorAll('article'));
  const own = articles.map(readArticle).find((p) => p?.url.endsWith(`/status/${id}`));
  return own ?? { url: `https://x.com${location.pathname.split('/').slice(0, 4).join('/')}`, page_text: null, handle: null, date: null };
}
