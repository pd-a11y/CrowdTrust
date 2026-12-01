import { ApiError } from '@shared/api/errors';
import { drawable } from '@shared/model/known';
import { Panel } from '@shared/panel/controller';
import { api, feedback, handedOver, links, pageView, PENDING, startSite } from '../site';
import { ResultDialogs } from '../dialogs';
import { watchMore } from '../more';
import { notChecked, notRead, renderWebView } from '../view';

// The page's main is the panel's view, in place of the main the page loads with: the header, the main and the footer
// stay children of body, so the page fills its window (Pass 7.8). Dialogs open over the page, in body.
const root = document.body;
const fitMore = watchMore();
const mount = (content: HTMLElement) => {
  document.querySelector('body > main')?.replaceWith(content);
  fitMore();
};
let flow: ReturnType<typeof startSite> | null = null;
/** What gives no result leaves the page, which would take an open dialog away, with what is typed in it. */
const whenClear = (draw: () => void) => (flow ? flow.whenClear(draw) : draw());

// How this score was built and Score history open as dialogs over the result, not as pages of their own (22e, 22f).
// While one is open, the vote flow keeps the result it reads again with the token, and draws it when the dialog closes.
const dialogs = new ResultDialogs({ api, howItWorks: links.howItWorks, currentResult: () => panel.currentResult, closed: () => flow?.hostDialogClosed() });

const panel = new Panel(root, {
  api,
  links,
  feedback,
  render: (view, on, pageLinks) => renderWebView(view, { ...on, details: () => void dialogs.details(), history: () => void dialogs.history() }, pageLinks),
  mount,
  initial: { kind: 'start', text: '', alert: null },
  whenClear,
  onVote: (result, vote) => void flow?.start(result, vote),
  onReport: () => flow?.report(),
  onResult: (result) => {
    if (!result) return;
    flow?.resultShown();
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
    get checking() {
      return panel.checking;
    },
    update: (result, notice, isNew) => panel.update(result, notice, isNew),
    hostDialogOpen: () => dialogs.isOpen,
  }),
);

/** 22b: Check this post goes to the home, which checks the post there (21c); a pasted text's link has no text to check. */
function checkOnHome(id: string) {
  if (id.startsWith('x:')) sessionStorage.setItem(PENDING, `https://x.com/i/status/${id.slice(2)}`);
  location.assign('./');
}

const id = new URLSearchParams(location.search).get('post');
// The home hands over the result of its check, so the page shows it at once; a reload or a shared link reads the post.
const handed = id ? handedOver(id) : null;
if (handed) {
  void panel.showResult(handed);
} else if (id) {
  api.getPost(id).then(
    // One this version can't draw (20e) goes to the home.
    (r) => (drawable(r) ? panel.showResult(r) : whenClear(() => void panel.showResult(r))),
    (e: unknown) => {
      // 22b: never checked, or its record deleted at the author's request (UC-12); no post has an id of another form.
      if (e instanceof ApiError && (e.code === 'not_found' || e.code === 'invalid_request')) {
        mount(notChecked(() => checkOnHome(id)));
        document.title = 'CrowdTrust: Not checked yet';
      } else mount(notRead(e, () => location.reload()));
    },
  );
}
