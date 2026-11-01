// Sign-in, voting and account sheets (14–14h, 16, 17, 19, 19b, 25–25c). A vote is sent only after a verified sign-in.
import type { Api } from '../api/client';
import { ApiError } from '../api/errors';
import type { Result, User, Vote, VoteList } from '../api/types';
import type { Notice } from '../ui/parts';
import { openSheet, renderSheet, type Sheet, type SheetHandlers, type SheetLinks } from '../ui/sheets';
import { AuthError, type AuthPort, type AuthUser, type ConsentStore } from './port';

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

export interface FlowOptions {
  panel: FlowView;
  api: Api;
  auth: AuthPort;
  consent: ConsentStore;
  links: SheetLinks;
  /** The website names its dialogs by their own ids (26b, 27, 27b). */
  titleId?: (sheet: Sheet) => string;
}

export class VoteFlow {
  private vote: Vote | null = null;
  private target: Result | null = null;
  private opener: Element | null = null;
  private dialog: HTMLDialogElement | null = null;
  private sheets: Sheet[] = [];
  private me: User | null = null;

  constructor(private readonly o: FlowOptions) {}

  private get sheet(): Sheet | null {
    return this.sheets.at(-1) ?? null;
  }

  /** A Fake or Real tap. */
  async start(result: Result, vote: Vote): Promise<void> {
    this.target = result;
    this.vote = vote;
    this.open();
    const user = this.o.auth.current();
    if (!user) return this.show({ kind: 'vote_sign_in', vote });
    if (!user.emailVerified) return this.show({ kind: 'verify', email: user.email, vote, notYet: false });
    await this.send();
  }

  /** Menu in the post header (25, 25b). */
  menu(): void {
    this.drop();
    this.open();
    const user = this.o.auth.current();
    this.show({ kind: 'menu', email: user?.emailVerified ? user.email : null });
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

  readonly account = {
    myVotes: async () => this.o.panel.showVotes(await this.o.api.listMyVotes()),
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
    google: () => void this.consented('google'),
    email: () => {
      const from = this.sheet?.kind;
      if (from === 'choose') this.show({ kind: 'sign_in', email: '', error: null });
      else void this.consented('email');
    },
    agree: async () => {
      await this.o.consent.set();
      const next = this.sheet?.kind === 'privacy' ? this.sheet.next : 'email';
      this.sheets.pop();
      if (next === 'google') await this.google();
      else this.show({ kind: 'sign_up', email: '', error: null });
    },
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
    submit: (fields) => void this.submit(fields),
    resendReset: () => {
      if (this.sheet?.kind === 'reset_sent') void this.o.auth.sendPasswordReset(this.sheet.email).catch(() => undefined);
    },
    verified: () => void this.verified(),
    resend: () => void this.o.auth.resendVerification(),
    differentEmail: async () => {
      const email = this.o.auth.current()?.email ?? '';
      await this.o.auth.signOut();
      this.show({ kind: 'sign_up', email, error: null });
    },
    confirmDelete: () => void this.deleteAccount(),
  };

  private open(): void {
    this.opener = document.activeElement;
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
    this.dialog?.close();
    this.dialog?.remove();
    this.dialog = null;
    this.sheets = [];
    if (this.opener instanceof HTMLElement && this.opener.isConnected) {
      if (this.opener.hasAttribute('aria-expanded')) this.opener.setAttribute('aria-expanded', 'false');
      this.opener.focus();
    }
  }

  private drop(): void {
    this.vote = null;
    this.target = null;
  }

  /** Close or Not now: the held vote is dropped. */
  private dismiss(): void {
    this.finish();
    this.vote = null;
  }

  private async consented(next: 'google' | 'email'): Promise<void> {
    if (!(await this.o.consent.get())) return this.show({ kind: 'privacy', next });
    if (next === 'google') await this.google();
    else this.show({ kind: 'sign_up', email: '', error: null });
  }

  private async google(): Promise<void> {
    try {
      await this.signedIn(await this.o.auth.signInWithGoogle());
    } catch (e) {
      if (e instanceof AuthError && e.code === 'cancelled') {
        const voting = this.vote !== null;
        this.finish();
        this.vote = null;
        const result = this.o.panel.currentResult;
        if (voting && result) this.o.panel.update(result, 'sign_in_cancelled');
        return;
      }
      this.show({ kind: 'failed', vote: this.vote });
    }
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
      if (code === 'unauthorized') return this.show({ kind: 'vote_sign_in', vote });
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
