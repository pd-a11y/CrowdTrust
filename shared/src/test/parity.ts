// Compares rendered markup with a package screen, after the documented fixes.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

export const PASTE_NAME = 'Paste a link to a post, or the text itself';

export function screen(path: string): Document {
  const file = resolve(process.cwd(), '..', 'shared/ui/screens', path);
  return new DOMParser().parseFromString(readFileSync(file, 'utf8'), 'text/html');
}

/** Markup the app changes on purpose: landmarks, native dialogs, demo-only attributes, and the report note's length limit. */
export function applyFixes(doc: Document): Document {
  // The API takes a note of 500 characters at most; the screens' box has no limit yet.
  doc.querySelectorAll('#report-details').forEach((el) => el.setAttribute('maxlength', '500'));
  doc.querySelectorAll('.ct-appbar ~ header.ct-post').forEach((el) => rename(el, 'section'));
  doc.querySelectorAll('aside.ct-factcheck--related').forEach((el) => rename(el, 'div').setAttribute('role', 'group'));
  doc.querySelectorAll('main main.ct-result').forEach((el) => rename(el, 'div'));
  doc.querySelectorAll('[data-ct-demo-focus]').forEach((el) => el.removeAttribute('data-ct-demo-focus'));
  doc.querySelectorAll('.ct-scrim').forEach((el) => el.remove());
  doc.querySelectorAll('section.ct-sheet').forEach((el) => {
    const dialog = rename(el, 'dialog');
    dialog.removeAttribute('role');
    dialog.removeAttribute('aria-modal');
    if (dialog.querySelector(':scope > .ct-field')) {
      const form = doc.createElement('form');
      form.append(...Array.from(dialog.childNodes).filter((n) => !(n instanceof Element && n.classList.contains('ct-sheet__head'))));
      dialog.append(form);
    }
    dialog.querySelector('#password')?.removeAttribute('value');
  });
  return doc;
}

function rename(el: Element, tag: string): Element {
  const next = el.ownerDocument.createElement(tag);
  for (const a of Array.from(el.attributes)) next.setAttribute(a.name, a.value);
  next.append(...Array.from(el.childNodes));
  el.replaceWith(next);
  return next;
}

/**
 * One line per node; hrefs, form handlers and indentation dropped. A template's children are its content (they are not
 * the element's own, in a parsed screen as in rendered markup), so a template is compared by what it holds.
 */
export function lines(root: Element): string[] {
  const out: string[] = [];
  const walk = (node: Node, depth: number) => {
    const pad = '  '.repeat(depth);
    if (node.nodeType === Node.TEXT_NODE) {
      const t = node.textContent ?? '';
      if (/^\s*$/.test(t) && t.includes('\n')) return;
      out.push(`${pad}"${t.replace(/\s+/g, ' ')}"`);
      return;
    }
    if (!(node instanceof Element)) return;
    const attrs = Array.from(node.attributes)
      .filter((a) => !['onsubmit', 'action'].includes(a.name))
      .map((a) => (a.name === 'href' ? 'href' : `${a.name}="${a.value}"`))
      .sort();
    out.push(`${pad}<${node.tagName.toLowerCase()}${attrs.length ? ' ' + attrs.join(' ') : ''}>`);
    if (!(node instanceof HTMLTemplateElement)) return node.childNodes.forEach((c) => walk(c, depth + 1));
    node.content.childNodes.forEach((c) => walk(c, depth + 1));
    // js/ct.js clones the content; children of the element itself would never be shown, so they count as a difference.
    if (node.childNodes.length) out.push(`${pad}  (${node.childNodes.length} nodes outside the template's content)`);
  };
  walk(root, 0);
  return out;
}
