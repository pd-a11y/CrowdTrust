// 24 Needs votes (FR-OP-2), for signed-in users.
import type { NeedsVotesList } from '@shared/api/types';
import { h } from '@shared/ui/h';
import { rowScore, rowText } from '@shared/ui/parts';
import { api, auth, startSite } from '../site';

if (!auth.current()?.emailVerified) location.replace('./');
startSite('needs');

function row(post: NeedsVotesList['posts'][number]) {
  const who = post.author_handle ? ` on the post by @${post.author_handle}` : ' on this pasted text';
  return h(
    'li',
    { class: 'ct-needs__row' },
    h('p', { class: 'ct-needs__text' }, ...rowText(post)),
    rowScore(post),
    h('a', { class: 'ct-button', href: `result.html?post=${encodeURIComponent(post.post_id)}` }, 'Vote', h('span', { class: 'ct-sr' }, who)),
  );
}

const list = await api.listNeedsVotes().catch(() => null);
document.querySelector('.ct-needs')?.append(...(list?.posts ?? []).map(row));
