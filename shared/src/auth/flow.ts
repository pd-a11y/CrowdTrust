// Voting and account flow: sheets 14–14e, 16, 17, 19, 19b. The vote is sent only after a verified sign-in.
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { Result, User, Vote } from '../api/types';
import type { Notice } from '../ui/parts';
import type { VoteList } from '../api/types';

/** What the flow needs from the side panel or a website page. */
export interface FlowView {
  readonly root: HTMLElement;
  readonly currentResult: Result | null;
  update(result: Result, notice?: Notice | null, isNewAccount?: boolean): void;
  showAccount(email: string, provider: 'password' | 'google'): void;
  showVotes(votes: VoteList): void;
  leaveAccount(): void;
  newCheck(): void;
}
import { openSheet, renderSheet, type Sheet, type SheetHandlers } from '../ui/sheets';
import { AuthError, type AuthPort, type AuthUser, type ConsentStore } from './port';

export interface FlowOptions {
  panel: FlowView;
  api: Api;
  auth: AuthPort;
  consent: ConsentStore;
  privacyUrl: string;
}

export class VoteFlow {
  private vote: Vote | null = null;
  private target: Result | null = null;
  private opener: Element | null = null;
  private dialog: HTMLDialogElement | null = null;
  private sheet: Sheet | null = null;
  private me: User | null = null;

  constructor(private readonly o: FlowOptions) {}

  /** A Fake or Real tap. */
  async start(result: Result, vote: Vote): Promise<void> {
    this.target = result;
    this.vote = vote;
    this.opener = document.activeElement;
    const user = this.o.auth.current();
    if (!user) return this.show({ kind: 'sign_in', vote });
    if (!user.emailVerified) return this.show({ kind: 'verify', email: user.email, vote, notYet: false });
    await this.send();
  }

  /** The Menu button. */
  menu(): void {
    const user = this.o.auth.current();
    if (user?.emailVerified) return this.o.panel.showAccount(user.email, user.provider);
    this.target = null;
    this.vote = null;
    this.opener = document.activeElement;
    this.show(user ? { kind: 'verify', email: user.email, vote: null, notYet: false } : { kind: 'sign_in', vote: null });
  }

  readonly account = {
    myVotes: async () => this.o.panel.showVotes(await this.o.api.listMyVotes()),
    signOut: async () => {
      await this.o.auth.signOut();
      this.me = null;
      this.o.panel.leaveAccount();
      await this.refresh();
    },
    delete: () => {
      this.opener = document.activeElement;
      this.show({ kind: 'delete' });
    },
  };

  private handlers: SheetHandlers = {
    close: () => this.dismiss(),
    google: () => void this.consented('google'),
    email: () => void this.consented('email'),
    agree: async () => {
      await this.o.consent.set();
      if (this.sheet?.kind === 'privacy' && this.sheet.next === 'google') await this.google();
      else this.show({ kind: 'email', mode: 'sign_up', email: '', error: null });
    },
    submitEmail: (email, password) => void this.submitEmail(email, password),
    switchEmailMode: () => {
      if (this.sheet?.kind === 'email') this.show({ ...this.sheet, mode: this.sheet.mode === 'sign_up' ? 'sign_in' : 'sign_up', error: null });
    },
    verified: () => void this.verified(),
    resend: () => void this.o.auth.resendVerification(),
    differentEmail: async () => {
      const email = this.o.auth.current()?.email ?? '';
      await this.o.auth.signOut();
      this.show({ kind: 'email', mode: 'sign_up', email, error: null });
    },
    confirmDelete: () => void this.deleteAccount(),
  };

  private show(sheet: Sheet): void {
    this.sheet = sheet;
    this.dialog?.remove();
    const container = this.o.panel.root.querySelector('.ct-panel') ?? this.o.panel.root;
    this.dialog = openSheet(container, renderSheet(sheet, this.handlers, this.o.privacyUrl), () => this.dismiss());
  }

  private finish(): void {
    this.dialog?.close();
    this.dialog?.remove();
    this.dialog = null;
    this.sheet = null;
    if (this.opener instanceof HTMLElement && this.opener.isConnected) this.opener.focus();
  }

  /** Close or Not now: the held vote is dropped. */
  private dismiss(): void {
    this.finish();
    this.vote = null;
  }

  private async consented(next: 'google' | 'email'): Promise<void> {
    if (!(await this.o.consent.get())) return this.show({ kind: 'privacy', next });
    if (next === 'google') await this.google();
    else this.show({ kind: 'email', mode: 'sign_up', email: '', error: null });
  }

  private async google(): Promise<void> {
    try {
      await this.signedIn(await this.o.auth.signInWithGoogle());
    } catch (e) {
      if (e instanceof AuthError && e.code === 'cancelled') {
        this.finish();
        this.vote = null;
        const result = this.o.panel.currentResult;
        if (result) this.o.panel.update(result, 'sign_in_cancelled');
        return;
      }
      this.show({ kind: 'failed', vote: this.vote });
    }
  }

  private async submitEmail(email: string, password: string): Promise<void> {
    const sheet = this.sheet;
    if (sheet?.kind !== 'email') return;
    try {
      const user = sheet.mode === 'sign_up' ? await this.o.auth.signUpWithEmail(email, password) : await this.o.auth.signInWithEmail(email, password);
      await this.signedIn(user);
    } catch (e) {
      this.show({ ...sheet, email, error: e instanceof AuthError ? e.code : 'failed' });
    }
  }

  private async verified(): Promise<void> {
    const user = await this.o.auth.reload();
    if (user?.emailVerified) {
      await this.o.auth.token(true);
      await this.signedIn(user);
    } else if (this.sheet?.kind === 'verify') this.show({ ...this.sheet, notYet: true });
  }

  private async signedIn(user: AuthUser): Promise<void> {
    if (!user.emailVerified) return this.show({ kind: 'verify', email: user.email, vote: this.vote, notYet: false });
    this.finish();
    if (this.vote && this.target) await this.send();
    else await this.refresh();
  }

  /** FR-VT-1: the API checks the ID token on every vote. */
  private async send(): Promise<void> {
    const result = this.target;
    const vote = this.vote;
    if (!result || !vote) return;
    this.vote = null;
    try {
      const voted = await this.o.api.vote(result.post.post_id, vote);
      this.me ??= await this.o.api.getMe().catch(() => null);
      this.o.panel.update({ ...result, score: voted.score, reasons: voted.reasons, crowd: voted.crowd }, null, this.me?.is_new_account ?? false);
    } catch (e) {
      const code = e instanceof ApiError ? e.code : null;
      if (code === 'unauthorized') return this.show({ kind: 'sign_in', vote });
      if (code === 'email_not_verified') return this.show({ kind: 'verify', email: this.o.auth.current()?.email ?? '', vote, notYet: false });
      if (code === 'rate_limited') return this.o.panel.update(result, 'too_many_votes');
      await this.refresh();
    }
  }

  /** Reads the open post again, with or without the token. */
  private async refresh(): Promise<void> {
    const result = this.o.panel.currentResult;
    if (!result) return;
    const fresh = await this.o.api.getPost(result.post.post_id).catch(() => null);
    if (fresh) this.o.panel.update(fresh);
  }

  private async deleteAccount(): Promise<void> {
    await this.o.api.deleteMe();
    await this.o.auth.signOut();
    this.me = null;
    this.finish();
    this.o.panel.newCheck();
  }
}
