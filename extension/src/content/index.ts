import type { Message, PagePost } from '../shared/messages';
import { readArticle, readPagePost } from './read';

let pointed: PagePost | null = null;

document.addEventListener(
  'contextmenu',
  (e) => {
    const article = (e.target as Element | null)?.closest?.('article');
    pointed = article ? readArticle(article) : null;
  },
  true,
);

chrome.runtime.onMessage.addListener((message: Message, _sender, reply) => {
  if (message.type !== 'ct:read-post') return;
  reply(message.at === 'pointer' ? pointed : readPagePost(document));
});
