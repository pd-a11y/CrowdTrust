// 26 Account on the website; Delete account opens 26b.
import { h } from '@shared/ui/h';
import { fillWeight, weightBlock, yourVotes } from '@shared/ui/parts';
import { api, auth, links, pageView, resultUrl, startSite } from '../site';
import { busyLine } from '../view';

// Only a verified reader stays (26), and the page's own request needs the token: Firebase has the state a moment after
// the start, so the gate waits for it, at most STATE_WAIT_MS.
await auth.ready();
const user = auth.current();
if (!user?.emailVerified) location.replace('./');

const flow = startSite('account', pageView());

// The page is there at once, with Sign out and Delete account. The sentence of Your vote weight and the votes come into
// their sections when they are read; without an answer to GET /me, the block keeps its title and its link.
const weight = weightBlock(null, links.weighting);
const votesSection = h('section', { class: 'ct-webaccount__votes', 'aria-labelledby': 'votes-title' }, h('h2', { class: 'ct-webaccount__title', id: 'votes-title' }, 'Your votes'));

document.getElementById('app')!.replaceWith(
  h(
    'main',
    { class: 'ct-page' },
    h(
      'div',
      { class: 'ct-page__col ct-page__col--list ct-webaccount' },
      h('div', { class: 'ct-article' }, h('h1', null, 'Account')),
      h('p', { class: 'ct-account__email' }, user?.email ?? ''),
      h('p', { class: 'ct-account__via' }, user?.provider === 'google' ? 'Signed in with Google' : 'Signed in with email'),
      weight,
      votesSection,
      h('ul', { class: 'ct-account__links' }, h('li', null, h('a', { class: 'ct-link', href: links.privacy }, 'Privacy'))),
      h(
        'div',
        { class: 'ct-webaccount__actions' },
        h('button', { class: 'ct-button', type: 'button', onclick: () => void flow.account.signOut() }, 'Sign out'),
        h('p', { class: 'ct-account__note' }, 'On a shared computer, sign out when you’re done.'),
        h('button', { class: 'ct-button ct-button--text', type: 'button', onclick: () => flow.account.delete() }, 'Delete account'),
      ),
    ),
  ),
);

const record = api.getMe({ retry: true }).then(
  (me) => me.record && fillWeight(weight, me.record),
  () => undefined,
);
const list = await api.listMyVotes().catch(() => null);
if (list) votesSection.append(...yourVotes(list.votes, 'ct-webaccount__lead', null, resultUrl));
// A reader on the way home asked for nothing.
else if (user?.emailVerified) votesSection.append(busyLine());
await record;
document.documentElement.dataset.loaded = 'true';
