import { Panel } from '@shared/panel/controller';
import { api, auth, links, pageView, startSite } from '../site';
import { renderWebView } from '../view';

const user = auth.current();
if (!user?.emailVerified) location.replace('./');

const root = document.getElementById('app')!;
let flow: ReturnType<typeof startSite> | null = null;

const panel = new Panel(root, {
  api,
  links,
  render: renderWebView,
  initial: { kind: 'account', email: user?.email ?? '', provider: user?.provider ?? 'password' },
  onExit: () => location.assign('./'),
  account: { myVotes: () => void flow?.account.myVotes(), signOut: () => void flow?.account.signOut(), delete: () => flow?.account.delete() },
});

flow = startSite('account', pageView({ root, showVotes: (votes) => panel.showVotes(votes) }));
