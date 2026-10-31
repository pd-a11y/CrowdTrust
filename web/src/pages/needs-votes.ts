// 24 Needs votes (FR-OP-2), for signed-in users.
import type { NeedsVotesList } from '@shared/api/types';
import { bandWord } from '@shared/model/format';
import { h } from '@shared/ui/h';
import { icon } from '@shared/ui/icons';
import { api, auth, startSite } from '../site';

const BAND_ICON = { fake: 'cancel-fill', uncertain: 'do_not_disturb_on-fill', real: 'check_circle-fill' } as const;

if (!auth.current()?.emailVerified) location.replace('./');
startSite('needs');

function row(post: NeedsVotesList['posts'][number]) {
  const who = post.author_handle ? `@${post.author_handle}` : 'Pasted text';
  return h(
    'li',
    { class: 'ct-needs__row' },
    h('p', { class: 'ct-needs__text' }, h('span', { class: 'ct-needs__handle' }, who), post.text),
    h(
      'p',
      { class: 'ct-needs__score' },
      h('span', { class: 'ct-needs__num' }, post.trust_index),
      h('span', { class: 'ct-band' }, icon(BAND_ICON[post.band], `ct-tone-${post.band}`), bandWord[post.band]),
      h('span', { class: 'ct-sr' }, `, Trust Index ${post.trust_index} out of 100`),
    ),
    h('a', { class: 'ct-button', href: `result.html?post=${encodeURIComponent(post.post_id)}` }, 'Vote', h('span', { class: 'ct-sr' }, post.author_handle ? ` on the post by ${who}` : ' on this pasted text')),
  );
}

const list = await api.listNeedsVotes().catch(() => null);
document.querySelector('.ct-needs')?.append(...(list?.posts ?? []).map(row));
