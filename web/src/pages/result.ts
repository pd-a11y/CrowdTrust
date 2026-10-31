import { Panel } from '@shared/panel/controller';
import { api, links, pageView, PENDING, startSite } from '../site';
import { renderWebView } from '../view';

const root = document.getElementById('app')!;
let flow: ReturnType<typeof startSite> | null = null;

const panel = new Panel(root, {
  api,
  links,
  render: renderWebView,
  initial: { kind: 'start', text: '', alert: null },
  onVote: (result, vote) => void flow?.start(result, vote),
  onResult: (result) => {
    if (!result) return;
    history.replaceState(null, '', `result.html?post=${encodeURIComponent(result.post.post_id)}`);
    document.title = `CrowdTrust: Trust Index ${result.score?.trust_index ?? ''}`.trim();
  },
});

flow = startSite(
  'result',
  pageView({
    root,
    get currentResult() {
      return panel.currentResult;
    },
    update: (result, notice, isNew) => panel.update(result, notice, isNew),
  }),
);

const id = new URLSearchParams(location.search).get('post');
const pending = sessionStorage.getItem(PENDING);
if (id) {
  api.getPost(id).then((r) => panel.showResult(r), () => panel.newCheck());
} else if (pending) {
  sessionStorage.removeItem(PENDING);
  panel.checkText(pending);
}
