// Sign-in, voting, account and report sheets (14–14h, 16, 17, 19, 19b, 25–25e). A vote is sent only after a verified sign-in.
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { PostId, Result, User, Vote, VoteList } from '../api/types';
import type { Feedback, ProblemReport } from '../feedback';
import type { Notice } from '../ui/parts';
import { openSheet, renderSheet, type Sheet, type SheetHandlers, type SheetLinks } from '../ui/sheets';
import { AuthError, type AuthPort, type AuthUser, type ConsentStore, NOTICE_VERSION } from './port';

/** What the flow needs from the side panel or a website page. */
export interface FlowView {
  readonly root: HTMLElement;
  readonly currentResult: Result | null;
  /** Whether a check is out, or its answer waits until no sheet is open. */
  readonly checking?: boolean;
  update(result: Result, notice?: Notice | null, isNewAccount?: boolean): void;
  showAccount(email: string, provider: 'password' | 'google'): void;
  showVotes(votes: VoteList): void;
  leaveAccount(): void;
  newCheck(): void;
  /**
   * Whether a dialog of the host's own is open over the result: on the website, How this score was built (22e) and
   * Score history (22f). The host calls `VoteFlow.hostDialogClosed()` when it closes.
   */
  hostDialogOpen?(): boolean;
}

/** The vote chosen before a full-page sign-in, and the post it is for. */
export interface HeldVote {
  postId: PostId;
  vote: Vote;
}

export interface FlowOptions {
  panel: FlowView;
  api: Api;
  auth: AuthPort;
  consent: ConsentStore;
  /**
   * Where a waiting vote is kept while a full-page sign-in with Google has the page (system design 4.1.7); `take` reads
   * it and removes it. The website's: the side panel never leaves its page, and has none.
   */
  held?: { set(postId: PostId, vote: Vote): void; take(): HeldVote | null };
  /** How it works and the privacy policy, which opens in a new tab unless the host asks for the same one (the website, 27c). */
  links: SheetLinks;
  /** Where Report a problem goes (FR-CL-8). */
  feedback?: Feedback;
  /** The website names its dialogs by their own ids (26b, 27, 27b). */
  titleId?: (sheet: Sheet) => string;
}

export class VoteFlow {
  private vote: Vote | null = null;
  private target: Result | null = null;
  private opener: Element | null = null;
  /** The post that was open then. */
  private openedOn: PostId | null = null;
  private dialog: HTMLDialogElement | null = null;
  private sheets: Sheet[] = [];
  private me: User | null = null;
  /**
   * The first request of a page load, or of the panel, goes out before Firebase has the sign-in state, so without the
   * token: once the state is known and the reader is signed in, the open result is read again with it, once, or the
   * first result shown after that is. `waiting` for the state, `due` until a result is open, `done` after.
   */
  private retoken: 'waiting' | 'due' | 'done';
  /**
   * The answer of that read, kept while a sheet or a dialog of the host's is open: drawn then, the panel's redraw would
   * take the sheet away, or empty the words in the dialog (22e). It is drawn when the last of them closes, if the result
   * open then is still the one read without the token.
   */
  private reread: { result: Result; fresh: Result } | null = null;
  /**
   * A vote's answer, or the post read again, kept as `reread` is, and drawn if the result open then is still that one.
   * `newer`: it came after the answer of a check that waits, and is drawn on that one.
   */
  private late: { result: Result | null; newer: boolean; draw: () => void } | null = null;
  /** What the host draws once nothing is open over its page: the answer of a check. */
  private waiting: (() => void)[] = [];
  /** From the tap until the vote's answer is drawn: until then the two buttons don't respond (B.5). */
  private sending = false;
  /** How many votes have been answered: a read that began before one was answered is older than that answer. */
  private answered = 0;
  /** The result the too-many-votes line (17) was drawn on: the read with the token, drawn over it, keeps the line. */
  private refused: Result | null = null;
  /** The vote this page came back with from a full-page sign-in, until that has been dealt with; a newer tap drops it. */
  private returned: HeldVote | null = null;
  /** Lets go on what waits for the first result shown: the return from a full-page sign-in. */
  private onShown: (() => void) | null = null;
  /** The page is leaving for a full-page sign-in, or has left. */
  private leaving = false;

  constructor(private readonly o: FlowOptions) {
    // Signed in at the start (a state there at once): the first request carried the token already.
    this.retoken = o.auth.current() ? 'done' : 'waiting';
    if (this.retoken === 'waiting') void o.auth.ready().then(() => this.stateKnown());
  }

  /** The host has shown a result (its `onResult`). */
  resultShown(): void {
    const result = this.o.panel.currentResult;
    if (result) this.onShown?.();
    if (this.retoken !== 'due' || !result) return;
    this.retoken = 'done';
    void this.o.api.getPost(result.post.post_id).then(
      (fresh) => {
        this.reread = { result, fresh };
        this.drawReread();
      },
      () => undefined,
    );
  }

  /** The host's dialog over the result has closed: what was kept while it was open is drawn now. */
  hostDialogClosed(): void {
    this.drawKept();
  }

  /** The host has drawn its page anew: what was kept while a sheet was open that went with the page before is drawn now. */
  pageDrawn(): void {
    this.drawKept();
  }

  /**
   * For the host: runs `draw` at once, or when no sheet and no dialog of the host's is open any more. A check takes
   * seconds, and its answer is not to take away a sheet opened meanwhile, with what is typed in it.
   */
  whenClear(draw: () => void): void {
    if (this.covered) this.waiting.push(draw);
    else draw();
  }

  /** A sheet, or a dialog of the host's, is open. A sheet the panel has drawn over meanwhile is not. */
  private get covered(): boolean {
    return this.dialog?.isConnected === true || this.o.panel.hostDialogOpen?.() === true;
  }

  /** Draws now, or once nothing is open over the result. */
  private draw(draw: () => void): void {
    if (this.covered) this.late = { result: this.o.panel.currentResult, newer: this.waiting.length > 0, draw };
    else draw();
  }

  /**
   * A check's answer first: what was kept for the result before it is then dropped. Then the vote's answer: the read
   * with the token is older, and is dropped once the answer has taken its result's place.
   */
  private drawKept(): void {
    if (this.covered) return;
    this.waiting.splice(0).forEach((draw) => draw());
    const late = this.late;
    this.late = null;
    if (late && (late.newer || late.result === this.o.panel.currentResult)) late.draw();
    this.drawReread();
  }

  /** Draws the answer of the read with the token, unless a sheet or a dialog is open, or the result it was read for has gone. */
  private drawReread(): void {
    if (!this.reread || this.covered) return;
    const { result, fresh } = this.reread;
    this.reread = null;
    if (this.o.panel.currentResult !== result) return;
    if (this.refused === result) this.o.panel.update(fresh, 'too_many_votes');
    else this.o.panel.update(fresh);
  }

  /** A reader signed out, or a state not known within STATE_WAIT_MS, asks for nothing again. */
  private stateKnown(): void {
    if (this.retoken !== 'waiting') return;
    if (!this.o.auth.current()) {
      this.retoken = 'done';
      return;
    }
    this.retoken = 'due';
    this.resultShown();
  }

  /** Whether the page has left for a full-page sign-in: one the browser brings back from its cache still waits for it. */
  get away(): boolean {
    return this.leaving;
  }

  /**
   * Called once, at a page's start: ends a full-page sign-in with Google that came back here (system design 4.1.7). The
   * vote held for it is taken at once, so that no later load can send it. It is sent when its post is the result open,
   * or the first one shown; a newer tap on Fake or Real wins over it. `showsResult`: whether the page shows a result.
   */
  async resumeRedirect(showsResult = true): Promise<void> {
    const held = this.o.held?.take() ?? null;
    this.returned = showsResult ? held : null;
    let user: AuthUser | null = null;
    let failed = false;
    try {
      user = (await this.o.auth.redirected?.()) ?? null;
    } catch (e) {
      failed = !(e instanceof AuthError && e.code === 'cancelled');
    }
    if (user) await this.recordAgreement();
    // A failure without a vote (14e) needs no result.
    if (user || this.returned) await this.shown();
    const open = this.o.panel.currentResult;
    const vote = this.returned && this.returned.postId === open?.post.post_id ? this.returned.vote : null;
    this.returned = null;
    if (user) await this.cameBack(user, open, vote);
    else if (failed) this.cameBackFailed(open, vote);
    else if (vote) this.draw(() => open && this.o.panel.update(open, 'sign_in_cancelled'));
  }

  /** The result open now, or the first one shown. */
  private shown(): Promise<void> {
    return this.o.panel.currentResult ? Promise.resolve() : new Promise((resolve) => (this.onShown = resolve));
  }

  private async cameBack(user: AuthUser, open: Result | null, vote: Vote | null): Promise<void> {
    // A vote tapped meanwhile is on its way, and its answer draws the result.
    if (this.sending) return;
    // A sheet opened since the page's start is not this sign-in's to end, unless a newer vote waits in it.
    const elsewhere = this.dialog?.isConnected === true && this.vote === null;
    if (vote) {
      this.target = open;
      this.vote = vote;
      if (elsewhere) return this.send();
    }
    await this.arrived(user, elsewhere);
  }

  /** 14e, with the vote, so that Try again holds it again. Without one, a sheet opened since the page's start stays. */
  private cameBackFailed(open: Result | null, vote: Vote | null): void {
    if (!vote && this.dialog?.isConnected) return;
    this.draw(() => {
      if (vote) {
        this.target = open;
        this.vote = vote;
      }
      this.show({ kind: 'failed', vote });
    });
  }

  private get sheet(): Sheet | null {
    return this.sheets.at(-1) ?? null;
  }

  /** A Fake or Real tap. */
  async start(result: Result, vote: Vote): Promise<void> {
    if (this.sending) return;
    this.returned = null;
    this.target = result;
    this.vote = vote;
    this.open();
    const user = this.o.auth.current();
    if (!user) return this.show({ kind: 'vote_sign_in', vote });
    if (!user.emailVerified) return this.show({ kind: 'verify', email: user.email, vote, notYet: false });
    await this.send();
  }

  /** Menu in the post header (25, 25b). Over a result it starts with Check another post and ends with Report a problem. */
  menu(): void {
    this.drop();
    this.open();
    const user = this.o.auth.current();
    this.show({ kind: 'menu', email: user?.emailVerified ? user.email : null, overResult: this.o.panel.currentResult !== null });
  }

  /** Sign in in the website header (27). */
  signIn(): void {
    this.drop();
    this.open();
    this.show({ kind: 'choose', from: 'page' });
  }

  /** 28b: Sign in with the new password (27b). */
  signInWithEmail(): void {
    this.drop();
    this.open();
    this.show({ kind: 'sign_in', email: '', error: null });
  }

  /** 28c: Get a new link (14g). */
  resetPassword(): void {
    this.drop();
    this.open();
    this.show({ kind: 'reset', email: '', error: null });
  }

  /** Report a problem from the website's result page (22); the panel's Menu opens the same sheet. */
  report(): void {
    this.drop();
    this.open();
    this.show(this.reportSheet());
  }

  readonly account = {
    myVotes: async () => {
      const votes = await this.o.api.listMyVotes();
      // A sheet opened since, such as Delete account, stays, and the list is dropped: the reader asks for it again.
      if (!this.covered) this.o.panel.showVotes(votes);
    },
    signOut: async () => {
      await this.o.auth.signOut();
      this.me = null;
      this.o.panel.leaveAccount();
      await this.refresh();
    },
    delete: () => {
      this.open();
      this.show({ kind: 'delete' });
    },
  };

  private handlers: SheetHandlers = {
    close: () => this.dismiss(),
    back: () => this.back(),
    google: () => void this.busy(() => this.consented('google')),
    email: () => {
      const from = this.sheet?.kind;
      if (from === 'choose') this.show({ kind: 'sign_in', email: '', error: null });
      else void this.consented('email');
    },
    agree: () =>
      void this.busy(async () => {
        await this.o.consent.set(NOTICE_VERSION);
        const next = this.sheet?.kind === 'privacy' ? this.sheet.next : 'email';
        this.sheets.pop();
        if (next === 'vote') await this.agreedBeforeVote();
        else if (next === 'google') await this.google();
        else this.show({ kind: 'sign_up', email: '', error: null });
      }),
    signIn: () => {
      const sheet = this.sheet;
      if (sheet?.kind === 'menu') return this.show({ kind: 'choose', from: 'menu' });
      const email = sheet && 'email' in sheet && typeof sheet.email === 'string' ? sheet.email : '';
      this.show({ kind: 'sign_in', email, error: null });
    },
    signUp: () => void this.consented('email'),
    forgot: () => {
      const sheet = this.sheet;
      this.show({ kind: 'reset', email: sheet && 'email' in sheet && typeof sheet.email === 'string' ? sheet.email : '', error: null });
    },
    account: () => {
      const user = this.o.auth.current();
      this.finish();
      if (user) this.o.panel.showAccount(user.email, user.provider);
    },
    submit: (fields) => void this.busy(() => this.submit(fields)),
    resendReset: () => {
      if (this.sheet?.kind === 'reset_sent') void this.o.auth.sendPasswordReset(this.sheet.email).catch(() => undefined);
    },
    verified: () => void this.busy(() => this.verified()),
    resend: () => void this.o.auth.resendVerification(),
    differentEmail: async () => {
      const email = this.o.auth.current()?.email ?? '';
      await this.o.auth.signOut();
      this.show({ kind: 'sign_up', email, error: null });
    },
    confirmDelete: () => void this.busy(() => this.deleteAccount()),
    newCheck: () => {
      this.finish();
      this.o.panel.newCheck();
    },
    report: () => this.show(this.reportSheet()),
    sendReport: (report) => void this.busy(() => this.sendReport(report)),
  };

  private open(): void {
    this.opener = document.activeElement;
    this.openedOn = this.openPost;
  }

  private get openPost(): PostId | null {
    return this.o.panel.currentResult?.post.post_id ?? null;
  }

  /** Shows a sheet; Back returns to the one before. */
  private show(sheet: Sheet, replace = false): void {
    if (replace) this.sheets.pop();
    this.sheets.push(sheet);
    this.render();
  }

  private render(): void {
    const sheet = this.sheet;
    this.dialog?.remove();
    if (!sheet) return;
    if (this.opener?.hasAttribute('aria-expanded')) this.opener.setAttribute('aria-expanded', String(sheet.kind === 'menu'));
    const container = this.o.panel.root.querySelector('.ct-panel') ?? this.o.panel.root;
    const id = this.o.titleId?.(sheet) ?? 'sheet-title';
    this.dialog = openSheet(container, renderSheet(sheet, this.handlers, this.o.links, id), () => this.dismiss());
  }

  private back(): void {
    this.sheets.pop();
    if (this.sheets.length) this.render();
    else this.finish();
  }

  private finish(): void {
    // A sign-in can end after its sheet: then nothing closes here, and the focus stays where the reader has gone on to.
    const closing = this.dialog?.isConnected === true;
    this.dialog?.close();
    this.dialog?.remove();
    this.dialog = null;
    this.sheets = [];
    this.drawKept();
    const opener = closing ? this.openerNow() : null;
    if (opener?.hasAttribute('aria-expanded')) opener.setAttribute('aria-expanded', 'false');
    opener?.focus();
  }

  /**
   * The control that opened the sheet or, where the page has been drawn anew since, the one that stands in its place:
   * the Menu's on any view, Fake or Real on the same post only.
   */
  private openerNow(): HTMLElement | null {
    const { opener } = this;
    if (!(opener instanceof HTMLElement)) return null;
    if (opener.isConnected) return opener;
    if (!opener.hasAttribute('aria-haspopup') && this.openedOn !== this.openPost) return null;
    const name = (el: Element) => el.getAttribute('aria-label') ?? el.textContent;
    const alike = Array.from(this.o.panel.root.querySelectorAll<HTMLElement>(opener.tagName));
    return alike.find((el) => el.className === opener.className && name(el) === name(opener)) ?? null;
  }

  private drop(): void {
    this.forget();
    this.target = null;
  }

  /** No vote waits any more, here or for the load after a full-page sign-in that is still to leave. */
  private forget(): void {
    this.vote = null;
    this.o.held?.take();
  }

  /** Close or Not now: the held vote is dropped, before what was kept under the sheet is drawn. */
  private dismiss(): void {
    this.forget();
    this.finish();
  }

  /** The control that started a request is marked busy and disabled until it settles, so a second press can't repeat it. */
  private async busy(run: () => Promise<void>): Promise<void> {
    const control = document.activeElement;
    const button = control instanceof HTMLButtonElement && this.dialog?.contains(control) ? control : null;
    button?.setAttribute('aria-busy', 'true');
    if (button) button.disabled = true;
    try {
      await run();
    } finally {
      button?.removeAttribute('aria-busy');
      if (button) button.disabled = false;
    }
  }

  private reportSheet(): Sheet {
    return { kind: 'report', factCheck: this.o.panel.currentResult?.fact_check?.found === true, error: null };
  }

  private async sendReport(report: ProblemReport): Promise<void> {
    const result = this.o.panel.currentResult;
    const sheet = this.sheet;
    if (!result || sheet?.kind !== 'report') return;
    try {
      await this.o.feedback?.report(result.post.post_id, report);
      this.show({ kind: 'report_sent' }, true);
    } catch {
      this.show({ ...sheet, error: 'failed' }, true);
    }
  }

  /** The notice comes first unless this browser remembers that the user agreed to this version of it (14b). */
  private async consented(next: 'google' | 'email'): Promise<void> {
    if ((await this.o.consent.get()) !== NOTICE_VERSION) return this.show({ kind: 'privacy', next });
    if (next === 'google') await this.google();
    else this.show({ kind: 'sign_up', email: '', error: null });
  }

  private async google(): Promise<void> {
    const dialog = this.dialog;
    let stays = false;
    // A popup can be refused late: a reader who has left its sheet keeps the page, and what was opened since.
    const beforeLeave = () => {
      stays = this.dialog !== dialog;
      if (stays) throw new AuthError('cancelled');
      this.leave();
    };
    try {
      await this.signedIn(await this.o.auth.signInWithGoogle(beforeLeave));
    } catch (e) {
      if (stays) return;
      // The page stays, and a vote waits here, not for another load.
      this.leaving = false;
      this.o.held?.take();
      // The reader has gone on to another sheet, which is not this sign-in's to end, nor the vote that waits there.
      if (this.left(dialog)) return;
      if (e instanceof AuthError && e.code === 'cancelled') {
        const voting = this.vote !== null;
        this.vote = null;
        this.finish();
        const result = this.o.panel.currentResult;
        if (voting && result) this.o.panel.update(result, 'sign_in_cancelled');
        return;
      }
      this.show({ kind: 'failed', vote: this.vote });
    }
  }

  /** The page leaves for a full-page sign-in, and what waits here is lost: the vote goes where the next load finds it. */
  private leave(): void {
    this.leaving = true;
    if (this.vote && this.target) this.o.held?.set(this.target.post.post_id, this.vote);
  }

  private async submit({ email, password }: { email: string; password: string }): Promise<void> {
    const sheet = this.sheet;
    if (sheet?.kind === 'reset') {
      try {
        await this.o.auth.sendPasswordReset(email);
      } catch (e) {
        if (e instanceof AuthError && e.code === 'invalid_email') return this.show({ ...sheet, email, error: 'invalid_email' }, true);
      }
      return this.show({ kind: 'reset_sent', email });
    }
    if (sheet?.kind !== 'sign_in' && sheet?.kind !== 'sign_up') return;
    try {
      const user = sheet.kind === 'sign_up' ? await this.o.auth.signUpWithEmail(email, password) : await this.o.auth.signInWithEmail(email, password);
      await this.signedIn(user);
    } catch (e) {
      this.show({ ...sheet, email, error: e instanceof AuthError ? e.code : 'failed' }, true);
    }
  }

  private async verified(): Promise<void> {
    const user = await this.o.auth.reload();
    if (user?.emailVerified) {
      await this.o.auth.token(true);
      await this.signedIn(user);
    } else if (this.sheet?.kind === 'verify') this.show({ ...this.sheet, notYet: true }, true);
  }

  /** Whether another sheet than `dialog` is open: the reader has left that one since. */
  private left(dialog: HTMLDialogElement | null): boolean {
    return this.dialog !== dialog && this.dialog?.isConnected === true;
  }

  private async signedIn(user: AuthUser): Promise<void> {
    const dialog = this.dialog;
    await this.recordAgreement();
    await this.arrived(user, this.left(dialog));
  }

  private async recordAgreement(): Promise<void> {
    // System design 4.1.7: the notice came before sign-up, when the server didn't know the user, so the agreement this
    // browser remembers is recorded now. A failure is left for the vote, which brings the notice back.
    if ((await this.o.consent.get()) === NOTICE_VERSION) await this.o.api.recordConsent(NOTICE_VERSION).catch(() => undefined);
    this.me = null;
    // The result is read again below, or the vote's answer redraws it: the state's arrival asks for nothing more.
    this.retoken = 'done';
  }

  /** `elsewhere`: the sheet open now, and a vote held there, are not this sign-in's to end. */
  private async arrived(user: AuthUser, elsewhere: boolean): Promise<void> {
    if (elsewhere) return this.refresh();
    if (!user.emailVerified) return this.show({ kind: 'verify', email: user.email, vote: this.vote, notYet: false });
    this.finish();
    // A failed sign-in (14e) kept under that sheet: this one has put it right, and the vote it held is sent below.
    if (this.sheet?.kind === 'failed') this.finish();
    if (this.vote && this.target) await this.send();
    else await this.refresh();
  }

  /** Sends the held vote, one at a time: the account read before it and after it, the vote and the drawing of its answer. */
  private async send(): Promise<void> {
    if (this.sending) return;
    this.sending = true;
    try {
      await this.sendVote();
    } finally {
      this.sending = false;
    }
  }

  /** FR-VT-1: the API checks the ID token on every vote. */
  private async sendVote(): Promise<void> {
    const result = this.target;
    const vote = this.vote;
    if (!result || !vote) return;
    // An account that hasn't agreed to this version of the notice sees it first (14b), the vote held; when GET /me
    // fails, the vote goes and the server decides.
    this.me ??= await this.o.api.getMe().catch(() => null);
    if (this.me && this.me.privacy_notice_version !== NOTICE_VERSION) {
      // Held again: a sheet closed while GET /me was out has dropped it.
      this.vote = vote;
      this.target = result;
      return this.show({ kind: 'privacy', next: 'vote' });
    }
    this.forget();
    try {
      const voted = await this.o.api.vote(result.post.post_id, vote);
      this.answered++;
      this.me ??= await this.o.api.getMe().catch(() => null);
      const isNewAccount = this.me?.is_new_account ?? false;
      this.draw(() => this.o.panel.update({ ...result, score: voted.score, reasons: voted.reasons, crowd: voted.crowd }, null, isNewAccount));
    } catch (e) {
      const code = e instanceof ApiError ? e.code : null;
      // Three refusals the user can put right: the vote is held again, and sent after signing in, verifying or agreeing.
      if (code === 'unauthorized' || code === 'email_not_verified' || code === 'consent_required') {
        this.vote = vote;
        this.target = result;
      }
      if (code === 'unauthorized') return this.show({ kind: 'vote_sign_in', vote });
      if (code === 'email_not_verified') return this.show({ kind: 'verify', email: this.o.auth.current()?.email ?? '', vote, notYet: false });
      if (code === 'rate_limited') {
        return this.draw(() => {
          // On the result open then: the post read with the token may have been drawn while the vote was out.
          const open = this.o.panel.currentResult;
          this.refused = open?.post.post_id === result.post.post_id ? open : result;
          this.o.panel.update(this.refused, 'too_many_votes');
        });
      }
      if (code === 'consent_required') {
        this.me = null;
        return this.show({ kind: 'privacy', next: 'vote' });
      }
      // Read once: the buttons wait for it.
      await this.refresh({ retry: false });
    }
  }

  /** Agree on the notice shown before a vote: the agreement is recorded, then the held vote is sent. */
  private async agreedBeforeVote(): Promise<void> {
    const dialog = this.dialog;
    try {
      await this.o.api.recordConsent(NOTICE_VERSION);
    } catch {
      // The sheet open now, and a vote held there, are not this agreement's to end.
      if (this.left(dialog)) return;
      // As a vote that failed: the vote is dropped and the result read again.
      this.finish();
      this.vote = null;
      return this.refresh();
    }
    this.me = null;
    if (this.left(dialog)) return;
    this.finish();
    await this.send();
  }

  /** Reads the open post again, with or without the token. */
  private async refresh(options?: { retry: boolean }): Promise<void> {
    const result = this.o.panel.currentResult;
    // A check that went out before the sign-in, or the sign-out, answers for the reader of then: its result is read again.
    if (!result && this.o.panel.checking) this.retoken = 'due';
    if (!result) return;
    const answered = this.answered;
    const fresh = await this.o.api.getPost(result.post.post_id, options).catch(() => null);
    if (fresh && this.answered === answered) this.draw(() => this.o.panel.update(fresh));
  }

  private async deleteAccount(): Promise<void> {
    await this.o.api.deleteMe();
    await this.o.auth.signOut();
    this.me = null;
    // First the new check: a check's answer that waits under the sheet is called off by it, and not drawn for a moment.
    this.o.panel.newCheck();
    this.finish();
  }
}
