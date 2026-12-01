// How this score was built (22e, 22i to 22l) and Score history (22f): dialogs over the result page, with the side panel's
// ledger and history list inside, without the app bar and the post, which the page behind them already shows.
import type { Api } from '@shared/api/client';
import type { History, Result } from '@shared/api/types';
import { h, type Child } from '@shared/ui/h';
import { historyList, iconButton, ledger } from '@shared/ui/parts';
import { openSheet } from '@shared/ui/sheets';
import { answerWords } from '@shared/ui/words';

interface Kind {
  title: string;
  id: string;
  /** The link on the page that opens the dialog, which gets the focus back when it closes. */
  opener: string;
}

const BUILT: Kind = { title: 'How this score was built', id: 'built-title', opener: '.ct-links a:first-child' };
const HISTORY: Kind = { title: 'Score history', id: 'history-title', opener: '.ct-links a:last-child' };

export interface DialogHost {
  api: Api;
  /** The open result's How it works page, at The record on Ethereum (22f). */
  howItWorks: string;
  currentResult(): Result | null;
  /** A dialog has closed: the vote flow draws the result it kept while the dialog was open. */
  closed?(): void;
}

/** Whether a press or a click landed on the dialog's scrim: on the dialog itself (the scrim is its backdrop), outside its box. */
function onScrim(dialog: HTMLDialogElement, e: MouseEvent): boolean {
  if (e.target !== dialog) return false;
  const box = dialog.getBoundingClientRect();
  return e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom;
}

/** The panel's sections hold their rows in a group; in a dialog the rows are the dialog's own children, as 22e and 22f draw them. */
const unwrap = (section: Element): Child[] => Array.from(section.childNodes);

export class ResultDialogs {
  private dialog: HTMLDialogElement | null = null;

  constructor(private readonly host: DialogHost) {}

  /** Whether one of the two dialogs is open. */
  get isOpen(): boolean {
    return this.dialog !== null;
  }

  /** 22e: the panel's 11d, as a dialog. Which words mattered is asked inside it (22i to 22l). */
  async details(): Promise<void> {
    const result = this.target();
    if (!result) return;
    const history = await this.host.api.getHistory(result.post.post_id).catch(() => null);
    if (this.covered) return;
    // The result open now, when it is still this post's: the page may have drawn the post again since the click.
    const open = this.host.currentResult();
    const shown = open?.post.post_id === result.post.post_id ? open : result;
    answerWords(this.open(BUILT, unwrap(ledger(shown, history))), (signal) => this.host.api.explanation(result.post.post_id, { signal }));
  }

  /** 22f: the panel's 18, as a dialog; without a history to list there is nothing to open. */
  async history(): Promise<void> {
    const result = this.target();
    if (!result) return;
    const history: History | null = await this.host.api.getHistory(result.post.post_id).catch(() => null);
    if (!history || this.covered) return;
    this.open(HISTORY, unwrap(historyList(history, `${this.host.howItWorks}#record`)));
  }

  /** Whether a dialog is open already: one of these two, or a sheet opened while the history was read, which stays. */
  private get covered(): boolean {
    return this.dialog !== null || document.querySelector('dialog[open]') !== null;
  }

  /** The result a dialog can open for; none while one is open or its request is still out. */
  private target(): Result | null {
    return this.dialog ? null : this.host.currentResult();
  }

  private open(kind: Kind, body: Child[]): HTMLDialogElement {
    const dialog = h(
      'dialog',
      { class: 'ct-sheet', 'aria-labelledby': kind.id },
      h('div', { class: 'ct-sheet__head' }, h('h2', { class: 'ct-sheet__title', id: kind.id }, kind.title), iconButton('Close', 'close', (e) => (e.preventDefault(), close()), 'end')),
      ...body,
    );
    const close = () => {
      dialog.close();
      dialog.remove();
      this.dialog = null;
      // Before the focus goes back: a redraw of the result replaces the link that opened the dialog.
      this.host.closed?.();
      document.querySelector<HTMLElement>(kind.opener)?.focus();
    };
    // A click on the scrim closes these two dialogs, which only show (22e, 22f); the website's forms stay open, so a stray
    // click loses nothing typed. The press has to start on the scrim too: a drag that selects text and ends outside the
    // box closes nothing.
    let pressed = false;
    dialog.addEventListener('pointerdown', (e) => {
      pressed = onScrim(dialog, e);
    });
    dialog.addEventListener('click', (e) => {
      if (pressed && onScrim(dialog, e)) close();
    });
    this.dialog = openSheet(document.body, dialog, close);
    return dialog;
  }
}
