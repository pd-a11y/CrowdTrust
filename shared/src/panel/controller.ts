// Side panel behaviour: check flow, progress, errors, sub-pages, state 13, the helpful answer and Which words mattered.
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { CheckRequest, History, Result, Vote, VoteList } from '../api/types';
import type { Feedback } from '../feedback';
import { MAX_TEXT, sameSubmission, toRequest } from '../model/input';
import { drawable } from '../model/known';
import { draftOf, fillWeight, type Change, type Draft, type Notice } from '../ui/parts';
import { answerWords } from '../ui/words';
import { readAlert, renderView, type Alert, type Links, type View } from './view';

export type Renderer = typeof renderView;

export interface LastSeen {
  get(postId: string): Promise<number | null>;
  set(postId: string, score: number): Promise<void>;
}

export interface PanelHost {
  api: Api;
  links: Links;
  lastSeen?: LastSeen;
  /** Where Was this explanation helpful? goes (FR-CL-7). Without it a thumb still answers, for this view only. */
  feedback?: Feedback;
  openExternal?(url: string): void;
  onResult?(result: Result | null): void;
  /** Runs `draw` at once, or when the sheet open over the panel has closed: how the answer of a check is drawn. */
  whenClear?(draw: () => void): void;
  /** A view has been drawn: a sheet that was open over the one before has gone with it. */
  onDrawn?(): void;
  onVote?(result: Result, vote: Vote): void;
  onMenu?(): void;
  /** Report a problem on the website's result page (22); in the panel it is in the Menu. */
  onReport?(): void;
  account?: { myVotes(): void; signOut(): void; delete(): void; clearData?(): Promise<void> };
  /** The website lays the same views out as pages. */
  render?: Renderer;
  /**
   * Where a rendered view goes; by default it is the root's only child. The website's result page puts it in place of the
   * page's main, so the header, the main and the footer stay children of body and the page fills its window (Pass 7.8).
   */
  mount?(content: HTMLElement): void;
  initial?: View;
  /** Back with nothing to go back to (website pages). */
  onExit?(): void;
}

export interface CheckInput {
  request: CheckRequest;
  draft: Draft;
}

const TYPICAL_MS = 10000;

/**
 * What the box says when a check fails (table 4.5): busy (20), too many checks (20b), a post that can't be checked (20c),
 * no connection (20d). A code this version doesn't map gives 20e, an answer it doesn't know.
 */
const CHECK_ALERTS: Record<string, Alert> = { service_unavailable: 'busy', rate_limited: 'rate_limited', check_failed: 'check_failed', network: 'network' };

export const checkAlert = (code: string): Alert => (Object.hasOwn(CHECK_ALERTS, code) ? CHECK_ALERTS[code]! : 'unknown');

/** The check that gives a result again: the post's own link, or its pasted text. */
function inputOf(result: Result | null): CheckInput | null {
  if (!result) return null;
  const { post } = result;
  return { request: post.url ? { url: post.url } : { text: post.text }, draft: draftOf(post) };
}

/** What the box holds of a check: its link, or its text. */
const textOf = ({ request }: CheckInput): string => request.url ?? request.text ?? '';

export class Panel {
  private view: View = { kind: 'start', text: '', alert: null };
  private last: CheckInput | null = null;
  private result: Result | null = null;
  private history: History | null = null;
  private abort: AbortController | null = null;
  /** The check on its way, until its answer is drawn, it fails or it is called off. */
  private running: { request: CheckRequest; signal: AbortSignal } | null = null;
  /** The row of Your votes tapped last, until another row or a check takes its place. */
  private opening: AbortController | null = null;
  private progress: CtProgress | null = null;
  private stack: { view: View; focus: string | null }[] = [];

  constructor(
    readonly root: HTMLElement,
    private readonly host: PanelHost,
  ) {
    root.addEventListener('click', (e) => {
      const a = (e.target as Element).closest('a[href^="http"]');
      if (a && host.openExternal) {
        e.preventDefault();
        host.openExternal((a as HTMLAnchorElement).href);
      }
    });
    // Which words mattered: js/ct.js opens the section on the details page and sends ct-words-ask;
    // the answer for that page's post goes in the section, in place, while it is open and the latest ask.
    answerWords(root, (signal) => (this.view.kind === 'details' ? this.host.api.explanation(this.view.result.post.post_id, { signal }) : null));
    if (host.initial) this.view = host.initial;
    this.render();
  }

  get current(): View {
    return this.view;
  }

  get currentResult(): Result | null {
    return this.result;
  }

  /** Whether a check is out, or its answer waits until no sheet is open. */
  get checking(): boolean {
    return this.running !== null;
  }

  /** From the paste box. The box is checked before anything is sent (01b, 01c), and focus stays in it. */
  checkText(text: string): void {
    const request = toRequest(text);
    const alert = !request ? 'empty' : request.text && request.text.length > MAX_TEXT ? 'too_long' : null;
    if (!request || alert) {
      this.show({ kind: 'start', text, alert });
      this.root.querySelector<HTMLTextAreaElement>('#paste')?.focus();
      return;
    }
    const draft: Draft = { handle: null, date: null, text: request.url ?? request.text ?? '', pasted: true };
    void this.run({ request, draft });
  }

  /**
   * From the toolbar or the context menu, with what the page showed. The post that is being checked already is left to its
   * check; another post takes its place (4.1.3, B.5).
   */
  async run(input: CheckInput): Promise<void> {
    if (this.running && !this.running.signal.aborted && sameSubmission(this.running.request, input.request)) return;
    this.callOff();
    const abort = (this.abort = new AbortController());
    const running = (this.running = { request: input.request, signal: abort.signal });
    try {
      await this.check(input, abort);
    } finally {
      if (this.running === running) this.running = null;
    }
  }

  /** Ends the check on its way and the read of a row of Your votes: only the request made next is drawn (4.1.3, B.5). */
  private callOff(): void {
    const { abort, opening } = this;
    this.abort = null;
    this.running = null;
    this.opening = null;
    abort?.abort();
    opening?.abort();
  }

  private async check(input: CheckInput, abort: AbortController): Promise<void> {
    this.last = input;
    this.result = null;
    this.history = null;
    this.host.onResult?.(null);
    this.show({ kind: 'checking', draft: input.draft, elapsed: 0, typical: TYPICAL_MS });
    try {
      const { result } = await this.host.api.check(input.request, {
        signal: abort.signal,
        onProgress: (p) => p.typical_seconds && this.restartProgress(p.typical_seconds * 1000),
      });
      if (this.abort !== abort) return;
      this.progress?.finish();
      if (!drawable(result)) throw new ApiError(200, 'unknown');
      await this.answer(abort, await this.prepare(result));
    } catch (e) {
      await this.answer(abort, () => this.showError(e, input));
    }
  }

  /**
   * Draws what a check gave, as long as it is the check the reader waits for (4.1.3, B.5). With a sheet open over the
   * panel it waits until that has closed: a check takes seconds, and the view drawn anew would take the sheet away, with
   * what was typed in it. Settles when it has been drawn or dropped, and throws what the drawing throws.
   */
  private answer(abort: AbortController, draw: () => void): Promise<void> {
    return new Promise((resolve, reject) => {
      const run = () => {
        try {
          if (this.abort === abort) draw();
          resolve();
        } catch (e) {
          reject(e);
        }
      };
      if (this.host.whenClear && this.abort === abort) this.host.whenClear(run);
      else run();
    });
  }

  /** A result, from a check, a row of Your votes or a stored result; one this version can't draw gives 20e. */
  async showResult(result: Result, notice: Notice | null = null, isNewAccount = false): Promise<void> {
    await this.present(result, () => true, notice, isNewAccount);
  }

  /** `wanted`: what the result needs is read first, and in that time the reader can go on to another post. */
  private async present(result: Result, wanted: () => boolean, notice: Notice | null = null, isNewAccount = false): Promise<void> {
    if (!drawable(result)) return this.unknownAnswer(result);
    const draw = await this.prepare(result, notice, isNewAccount);
    if (wanted()) draw();
  }

  /** Reads what a result needs besides itself, and gives what draws it. */
  private async prepare(result: Result, notice: Notice | null = null, isNewAccount = false): Promise<() => void> {
    const [{ change, history }, helpful] = await Promise.all([this.change(result), this.helpfulAnswer(result)]);
    return () => {
      // Seen from here on: a result that was dropped has not been (13).
      if (result.score) void this.host.lastSeen?.set(result.post.post_id, result.score.trust_index).catch(() => undefined);
      this.stack = [];
      this.result = result;
      this.history = history;
      this.show({ kind: 'result', result, change, notice, isNewAccount, helpful });
      this.host.onResult?.(result);
      window.CT?.glide(this.root.querySelector('.ct-strip'));
    };
  }

  /**
   * Re-render the open result, for example after a vote. Under a page with Back (details, history, account), the result
   * the page will go back to takes it, so Back shows it. Another post's is dropped.
   */
  update(result: Result, notice: Notice | null = null, isNewAccount = false): void {
    if (this.view.kind !== 'result') {
      const under = this.stack.find((entry) => entry.view.kind === 'result');
      if (under?.view.kind !== 'result' || under.view.result.post.post_id !== result.post.post_id || !drawable(result)) return;
      this.result = result;
      under.view = { ...under.view, result, notice, isNewAccount };
      return;
    }
    // Asked before drawable(), which is what finds an answer without a post.
    const { post } = (result ?? {}) as Partial<Result>;
    if (post && post.post_id !== this.view.result.post.post_id) return;
    if (!drawable(result)) return this.unknownAnswer(result);
    this.result = result;
    this.show({ ...this.view, result, notice, isNewAccount });
  }

  newCheck(text = ''): void {
    this.callOff();
    this.result = null;
    this.host.onResult?.(null);
    this.show({ kind: 'start', text, alert: null });
    this.root.querySelector<HTMLTextAreaElement>('#paste')?.focus();
  }

  /**
   * Check anyway (05, FR-RG-5): the same check again, with the gate overridden. A result this panel didn't check itself
   * has no check to repeat (the website's result page is handed its result by the home, or reads it by its link), so the
   * post it shows is checked by its own link, or its text.
   */
  private checkAnyway(): void {
    const input = this.last ?? inputOf(this.result);
    if (input) void this.run({ ...input, request: { ...input.request, override_gate: true } });
  }

  /** 20e: an answer this version can't show. The post's link, or its text, stays in the box with Try again. */
  private unknownAnswer(result: Result | null | undefined): void {
    const post = result && typeof result === 'object' ? result.post : null;
    this.result = null;
    this.host.onResult?.(null);
    this.show({ kind: 'start', text: post?.url ?? post?.text ?? '', alert: 'unknown' });
  }

  /** What changed since this post was last seen here, with the history read for it. */
  private async change(result: Result): Promise<{ change: Change | null; history: History | null }> {
    const store = this.host.lastSeen;
    if (!store || !result.score) return { change: null, history: null };
    const id = result.post.post_id;
    const before = await store.get(id);
    if (before === null || before === result.score.trust_index) return { change: null, history: null };
    const history = await this.host.api.getHistory(id).catch(() => null);
    const newest = history?.entries[0];
    return { change: newest ? { from: before, at: newest.at, cause: newest.cause } : null, history };
  }

  private helpfulAnswer(result: Result): Promise<boolean | null> {
    return this.host.feedback?.helpful(result.post.post_id).catch(() => null) ?? Promise.resolve(null);
  }

  /** A thumb under the explanation: the choice shows at once and is kept; focus stays on the pressed thumb. */
  private rate(helpful: boolean): void {
    if (this.view.kind !== 'result' || !this.result) return;
    this.show({ ...this.view, helpful });
    this.root.querySelector<HTMLElement>('.ct-helpful [aria-pressed="true"]')?.focus();
    void this.host.feedback?.rate(this.result.post.post_id, helpful).catch(() => undefined);
  }

  /** The history of `result`, read once while its post is the one open. */
  private async loadHistory(result: Result): Promise<History> {
    if (this.history) return this.history;
    const history = await this.host.api.getHistory(result.post.post_id);
    // One read since, with a newer result of the post (13), is the newer list.
    if (this.isOpen(result)) return (this.history ??= history);
    return history;
  }

  /** Whether the post of `result` is still the one open, though the result may have been drawn anew. */
  private isOpen(result: Result): boolean {
    return this.result?.post.post_id === result.post.post_id;
  }

  /**
   * A check that didn't give a result (table 4.5). Cancel returns to the box with its text. A link that can't be read
   * gives 04 to 04d by its reason. Otherwise the text stays in the box under the alert for the code; anything this version
   * doesn't know, an error that isn't the API's among them, gives 20e.
   */
  private showError(e: unknown, input: CheckInput): void {
    const error = e instanceof ApiError ? e : new ApiError(0, 'unknown');
    const text = textOf(input);
    if (error.code === 'aborted') return this.show({ kind: 'start', text, alert: null });
    if (error.code === 'post_unreadable') return this.show({ kind: 'unreadable', text, reason: error.reason });
    this.show({ kind: 'start', text, alert: checkAlert(error.code) });
  }

  private restartProgress(typical: number): void {
    if (this.view.kind !== 'checking') return;
    const el = this.root.querySelector('.ct-progress');
    const elapsed = Number(el?.getAttribute('data-ct-elapsed') ?? 0);
    this.progress?.stop();
    el?.setAttribute('data-ct-typical', String(typical));
    this.progress = window.CT?.progress(el, { typical, elapsed }) ?? null;
  }

  private show(view: View): void {
    if (view.kind === 'start' || view.kind === 'checking') this.stack = [];
    this.view = view;
    this.render();
  }

  /** A page with Back: details, history, account, votes. */
  push(view: View, focus: string | null = null): void {
    this.stack.push({ view: this.view, focus });
    this.view = view;
    this.render();
    this.root.querySelector<HTMLElement>('.ct-appbar a')?.focus();
  }

  /** Account (19), there at once; its private record is read each time it opens. */
  showAccount(email: string, provider: 'password' | 'google'): void {
    if (this.view.kind === 'account') return;
    this.push({ kind: 'account', email, provider, cleared: false, record: null }, '.ct-post__tools button:last-child');
    void this.readRecord(email);
  }

  /**
   * The sentence of Your vote weight, when GET /me has answered: for the account page of `email`, drawn or under Your
   * votes. It goes into the block in place, so the focus and a sheet open over the page stay. Without an answer, or
   * from a service that doesn't give the record, the block keeps its title and its link.
   */
  private async readRecord(email: string): Promise<void> {
    const me = await this.host.api.getMe({ retry: true }).catch(() => null);
    if (!me?.record) return;
    const { record } = me;
    const filled = (view: View): View => (view.kind === 'account' && view.email === email ? { ...view, record } : view);
    for (const entry of this.stack) entry.view = filled(entry.view);
    const view = filled(this.view);
    if (view === this.view) return;
    this.view = view;
    fillWeight(this.root.querySelector('.ct-weight'), record);
  }

  /** Your votes, when they have come: only on the account page they were asked from. */
  showVotes(votes: VoteList): void {
    if (this.view.kind !== 'account') return;
    this.push({ kind: 'votes', votes }, '.ct-account__links a');
  }

  /** Leaves the account pages, for example after signing out; a reader who has left them by then stays where they are. */
  leaveAccount(): void {
    if (this.view.kind !== 'account' && this.view.kind !== 'votes') return;
    while (this.view.kind === 'account' || this.view.kind === 'votes') {
      const prev = this.stack.pop();
      if (!prev) return this.newCheck();
      this.view = prev.view;
    }
    this.render();
  }

  /** 19d: Clear data on this device says it is done where its button was, and leaves you signed in. */
  private async clearData(): Promise<void> {
    if (this.view.kind !== 'account') return;
    await this.host.account?.clearData?.();
    const view: View = this.view;
    if (view.kind !== 'account') return;
    this.show({ ...view, cleared: true });
    this.root.querySelector<HTMLElement>('.ct-account > .ct-button--block')?.focus();
  }

  private render(): void {
    const content = (this.host.render ?? renderView)(
      this.view,
      {
        check: (text) => this.checkText(text),
        checkAnyway: () => this.checkAnyway(),
        newCheck: () => this.newCheck(),
        menu: () => this.host.onMenu?.(),
        cancel: () => this.abort?.abort(),
        vote: (vote) => this.result && this.host.onVote?.(this.result, vote),
        details: () => this.open('details', '.ct-links a:first-child'),
        history: () => this.open('history', '.ct-links a:last-child'),
        back: () => this.back(),
        myVotes: () => this.host.account?.myVotes(),
        signOut: () => this.host.account?.signOut(),
        deleteAccount: () => this.host.account?.delete(),
        openPost: (postId) => void this.openPost(postId),
        helpful: (helpful) => this.rate(helpful),
        clearData: () => void this.clearData(),
        report: () => this.host.onReport?.(),
      },
      this.host.links,
    );
    this.progress?.stop();
    this.progress = null;
    // js/ct.js stops the bar of Which words mattered when the bar leaves its section; a page replaced while the section
    // is open would otherwise keep the bar's timer running.
    this.root.querySelectorAll('.ct-words').forEach((section) => section.replaceChildren());
    if (this.host.mount) this.host.mount(content);
    else this.root.replaceChildren(content);
    if (this.view.kind === 'checking') {
      this.progress = window.CT?.progress(this.root.querySelector('.ct-progress'), { typical: this.view.typical, elapsed: this.view.elapsed }) ?? null;
    }
    this.host.onDrawn?.();
  }

  /**
   * A row in Your votes (19c) opens that post's result. Without it the box says busy, or no connection (20d) or too many
   * checks (20b). It is the current request from the tap on: a check still running under the list is called off, and
   * Back finds the box with its text, as after Cancel. An answer that comes after the reader has left the list, or tapped
   * another row, is dropped.
   */
  async openPost(postId: string): Promise<void> {
    this.callOff();
    const called: View = { kind: 'start', text: this.last ? textOf(this.last) : '', alert: null };
    for (const entry of this.stack) if (entry.view.kind === 'checking') entry.view = called;
    const from = this.view;
    const { signal } = (this.opening = new AbortController());
    const wanted = () => this.view === from && !signal.aborted;
    let result: Result;
    try {
      result = await this.host.api.getPost(postId, { signal });
    } catch (e) {
      if (!wanted()) return;
      return this.show({ kind: 'start', text: '', alert: readAlert(e) });
    }
    if (wanted()) await this.present(result, wanted);
  }

  /**
   * How this score was built and Score history, once the history has come. The page is dropped when the reader has gone
   * on by then: to a check, another post, a page, or a sheet, which stays.
   */
  private async open(kind: 'details' | 'history', from: string): Promise<void> {
    const { result: asked, abort } = this;
    if (!asked || this.view.kind !== 'result') return;
    const history = await this.loadHistory(asked).catch(() => null);
    const view: View = this.view;
    const result = this.result;
    const gone = this.abort !== abort || !this.isOpen(asked) || view.kind !== 'result' || this.root.querySelector('dialog[open]') !== null;
    if (!result || gone) return;
    if (kind === 'history') {
      if (history) this.push({ kind, result, history }, from);
    } else this.push({ kind, result, history }, from);
  }

  private back(): void {
    const prev = this.stack.pop();
    if (!prev) return this.host.onExit?.();
    this.view = prev.view;
    this.render();
    if (prev.focus) this.root.querySelector<HTMLElement>(prev.focus)?.focus();
  }
}
