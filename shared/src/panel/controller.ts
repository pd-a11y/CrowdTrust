// Side panel behaviour: check flow, progress, errors, sub-pages, state 13, late reasons (09b) and the helpful answer.
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { CheckRequest, History, Result, Vote, VoteList } from '../api/types';
import type { Feedback } from '../feedback';
import { MAX_TEXT, toRequest } from '../model/input';
import type { Change, Draft, Notice } from '../ui/parts';
import { revealResult } from '../ui/reveal';
import { renderView, type Links, type View } from './view';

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
  onVote?(result: Result, vote: Vote): void;
  onMenu?(): void;
  /** Report a problem on the website's result page (22); in the panel it is in the Menu. */
  onReport?(): void;
  account?: { myVotes(): void; signOut(): void; delete(): void; clearData?(): Promise<void> };
  /** The website lays the same views out as pages. */
  render?: Renderer;
  initial?: View;
  /** Back with nothing to go back to (website pages). */
  onExit?(): void;
}

export interface CheckInput {
  request: CheckRequest;
  draft: Draft;
}

const TYPICAL_MS = 10000;
/** 09b: the panel asks for late reasons every 2 seconds, up to 30 times, then shows 09c. */
const REASONS_EVERY_MS = 2000;
const REASONS_TRIES = 30;

interface ReasonsPoll {
  id: string;
  tries: number;
  timer: ReturnType<typeof setTimeout> | null;
}

export class Panel {
  private view: View = { kind: 'start', text: '', alert: null };
  private last: CheckInput | null = null;
  private result: Result | null = null;
  private history: History | null = null;
  private abort: AbortController | null = null;
  private progress: CtProgress | null = null;
  private stack: { view: View; focus: string | null }[] = [];
  private poll: ReasonsPoll | null = null;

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
    if (host.initial) this.view = host.initial;
    this.render();
  }

  get current(): View {
    return this.view;
  }

  get currentResult(): Result | null {
    return this.result;
  }

  /** From the paste box. The box is checked before anything is sent (01b, 01c). */
  checkText(text: string): void {
    const request = toRequest(text);
    if (!request) return this.show({ kind: 'start', text, alert: 'empty' });
    if (request.text && request.text.length > MAX_TEXT) return this.show({ kind: 'start', text, alert: 'too_long' });
    const draft: Draft = { handle: null, date: null, text: request.url ?? request.text ?? '', pasted: true };
    void this.run({ request, draft });
  }

  /** From the toolbar or the context menu, with what the page showed. */
  async run(input: CheckInput): Promise<void> {
    this.abort?.abort();
    this.stopPoll();
    const abort = (this.abort = new AbortController());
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
      await this.showResult(result);
    } catch (e) {
      if (this.abort !== abort) return;
      this.showError(e, input);
    }
  }

  async showResult(result: Result, notice: Notice | null = null, isNewAccount = false): Promise<void> {
    this.stack = [];
    this.result = result;
    this.history = null;
    const [change, helpful] = await Promise.all([this.change(result), this.helpfulAnswer(result)]);
    this.show({ kind: 'result', result, change, notice, isNewAccount, helpful });
    this.host.onResult?.(result);
    window.CT?.glide(this.root.querySelector('.ct-strip'));
    revealResult(this.root);
    this.watchReasons(result);
  }

  /** Re-render the open result, for example after a vote. */
  update(result: Result, notice: Notice | null = null, isNewAccount = false): void {
    if (this.view.kind !== 'result') return;
    this.result = result;
    this.show({ ...this.view, result, notice, isNewAccount });
    this.watchReasons(result);
  }

  newCheck(text = ''): void {
    const running = this.abort;
    this.abort = null;
    running?.abort();
    this.stopPoll();
    this.result = null;
    this.host.onResult?.(null);
    this.show({ kind: 'start', text, alert: null });
    this.root.querySelector<HTMLTextAreaElement>('#paste')?.focus();
  }

  private async change(result: Result): Promise<Change | null> {
    const store = this.host.lastSeen;
    if (!store || !result.score) return null;
    const id = result.post.post_id;
    const before = await store.get(id);
    await store.set(id, result.score.trust_index);
    if (before === null || before === result.score.trust_index) return null;
    const history = await this.loadHistory().catch(() => null);
    const newest = history?.entries[0];
    return newest ? { from: before, at: newest.at, cause: newest.cause } : null;
  }

  private helpfulAnswer(result: Result): Promise<boolean | null> {
    return this.host.feedback?.helpful(result.post.post_id).catch(() => null) ?? Promise.resolve(null);
  }

  /** A thumb under the explanation: the choice shows at once and is kept; focus stays on the pressed thumb. */
  private rate(helpful: boolean): void {
    if (this.view.kind !== 'result' || !this.result) return;
    this.show({ ...this.view, helpful });
    const pressed = this.root.querySelector<HTMLElement>('.ct-helpful [aria-pressed="true"]');
    pressed?.classList.add('is-just-pressed');
    pressed?.focus();
    void this.host.feedback?.rate(this.result.post.post_id, helpful).catch(() => undefined);
  }

  /** 09b: the score came back before its reasons, which fill in when ready; after 30 tries, 09c. */
  private watchReasons(result: Result): void {
    this.stopPoll();
    if (result.reasons_status !== 'pending') return;
    const poll: ReasonsPoll = { id: result.post.post_id, tries: 0, timer: null };
    this.poll = poll;
    const tick = async () => {
      poll.timer = null;
      if (this.poll !== poll || this.result?.post.post_id !== poll.id) return;
      if (this.view.kind === 'result') {
        const fresh = await this.host.api.getPost(poll.id).catch(() => null);
        const shown = this.result;
        if (this.poll !== poll || shown?.post.post_id !== poll.id) return;
        poll.tries += 1;
        if (this.view.kind === 'result') {
          if (fresh && fresh.reasons_status !== 'pending') return this.update(fresh);
          if (poll.tries >= REASONS_TRIES) return this.update({ ...shown, reasons_status: 'unavailable' });
        }
      }
      poll.timer = setTimeout(tick, REASONS_EVERY_MS);
    };
    poll.timer = setTimeout(tick, REASONS_EVERY_MS);
  }

  private stopPoll(): void {
    if (this.poll?.timer) clearTimeout(this.poll.timer);
    this.poll = null;
  }

  private async loadHistory(): Promise<History> {
    if (!this.result) throw new Error('no result');
    this.history ??= await this.host.api.getHistory(this.result.post.post_id);
    return this.history;
  }

  private showError(e: unknown, input: CheckInput): void {
    const code = e instanceof ApiError ? e.code : 'service_unavailable';
    const text = input.request.url ?? input.request.text ?? '';
    if (code === 'aborted') return this.show({ kind: 'start', text, alert: null });
    if (code === 'post_unreadable') return this.show({ kind: 'unreadable', text, reason: e instanceof ApiError ? e.reason : null });
    const alert = code === 'rate_limited' ? 'rate_limited' : 'busy';
    this.show({ kind: 'start', text, alert });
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

  showAccount(email: string, provider: 'password' | 'google'): void {
    if (this.view.kind === 'account') return;
    this.push({ kind: 'account', email, provider, cleared: false }, '.ct-post__tools button:last-child');
  }

  showVotes(votes: VoteList): void {
    this.push({ kind: 'votes', votes }, '.ct-account__links a');
  }

  /** Leaves the account pages, for example after signing out. */
  leaveAccount(): void {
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
        checkAnyway: () => this.last && void this.run({ ...this.last, request: { ...this.last.request, override_gate: true } }),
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
    this.root.replaceChildren(content);
    if (this.view.kind === 'checking') {
      this.progress = window.CT?.progress(this.root.querySelector('.ct-progress'), { typical: this.view.typical, elapsed: this.view.elapsed }) ?? null;
    }
  }

  /** A row in Your votes (19c) opens that post's result. */
  async openPost(postId: string): Promise<void> {
    const result = await this.host.api.getPost(postId).catch(() => null);
    if (result) await this.showResult(result);
    else this.show({ kind: 'start', text: '', alert: 'busy' });
  }

  private async open(kind: 'details' | 'history', from: string): Promise<void> {
    const result = this.result;
    if (!result || this.view.kind !== 'result') return;
    const history = await this.loadHistory().catch(() => null);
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
