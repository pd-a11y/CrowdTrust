// 24 Needs votes (FR-OP-2), for signed-in users.
import type { NeedsVotesList } from '@shared/api/types';
import { h } from '@shared/ui/h';
import { rowScore, rowText } from '@shared/ui/parts';
import { api, auth, resultUrl, startSite } from '../site';
import { busyLine } from '../view';

// Only a verified reader stays (24), and the page's own request needs the token: Firebase has the state a moment after
// the start, so the gate waits for it, at most STATE_WAIT_MS.
await auth.ready();
if (!auth.current()?.emailVerified) location.replace('./');
startSite('needs');

function row(post: NeedsVotesList['posts'][number]) {
  const who = post.author_handle ? ` on the post by @${post.author_handle}` : ' on this pasted text';
  return h(
    'li',
    { class: 'ct-needs__row' },
    h('p', { class: 'ct-needs__text' }, ...rowText(post)),
    rowScore(post),
    h('a', { class: 'ct-button', href: resultUrl(post.post_id) }, 'Vote', h('span', { class: 'ct-sr' }, who)),
  );
}

const list = await api.listNeedsVotes().catch(() => null);
const needs = document.querySelector('.ct-needs');
if (list) needs?.append(...list.posts.map(row));
// A reader on the way home asked for nothing.
else if (auth.current()?.emailVerified) needs?.replaceWith(busyLine());
