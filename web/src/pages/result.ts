import { ApiError } from '@shared/api/errors';
import { Panel } from '@shared/panel/controller';
import { api, feedback, links, pageView, PENDING, startSite } from '../site';
import { notChecked, renderWebView } from '../view';

const root = document.getElementById('app')!;
let flow: ReturnType<typeof startSite> | null = null;

const panel = new Panel(root, {
  api,
  links,
  feedback,
  render: renderWebView,
  initial: { kind: 'start', text: '', alert: null },
  onVote: (result, vote) => void flow?.start(result, vote),
  onReport: () => flow?.report(),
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
  api.getPost(id).then(
    (r) => panel.showResult(r),
    (e: unknown) => {
      // 22b: never checked, or its record deleted at the author's request (UC-12). Check this post starts a new check.
      if (e instanceof ApiError && e.code === 'not_found') {
        root.replaceChildren(notChecked(() => (id.startsWith('x:') ? panel.checkText(`https://x.com/i/status/${id.slice(2)}`) : location.assign('./'))));
        document.title = 'CrowdTrust: Not checked yet';
      } else panel.newCheck();
    },
  );
} else if (pending) {
  sessionStorage.removeItem(PENDING);
  panel.checkText(pending);
}
