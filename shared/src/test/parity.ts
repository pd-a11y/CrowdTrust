// Compares rendered markup with a package screen, after the documented fixes (plan 3.2, 3.3).
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

export const PASTE_NAME = 'Paste a link to a post, or the text itself';

export function screen(path: string): Document {
  const file = resolve(process.cwd(), '..', 'shared/ui/screens', path);
  return new DOMParser().parseFromString(readFileSync(file, 'utf8'), 'text/html');
}

/** The package's known gaps, fixed as the plan says. */
export function applyFixes(doc: Document): Document {
  doc.querySelectorAll('label[for="paste"]').forEach((l) => (l.textContent = PASTE_NAME));
  doc.querySelectorAll('.ct-appbar ~ header.ct-post').forEach((el) => rename(el, 'section'));
  doc.querySelectorAll('aside.ct-factcheck--related').forEach((el) => rename(el, 'div').setAttribute('role', 'group'));
  doc.querySelectorAll('main main.ct-result').forEach((el) => rename(el, 'div'));
  doc.querySelectorAll('[data-ct-demo-focus]').forEach((el) => el.removeAttribute('data-ct-demo-focus'));
  doc.querySelectorAll('.ct-scrim').forEach((el) => el.remove());
  doc.querySelectorAll('section.ct-sheet').forEach((el) => {
    const dialog = rename(el, 'dialog');
    dialog.removeAttribute('role');
    dialog.removeAttribute('aria-modal');
    const fields = Array.from(dialog.querySelectorAll(':scope > .ct-field, :scope > button[type="submit"]'));
    if (fields.length) {
      const form = doc.createElement('form');
      fields[0]!.before(form);
      form.append(...fields);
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

/** One line per node; hrefs, form handlers and indentation dropped. */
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
    node.childNodes.forEach((c) => walk(c, depth + 1));
  };
  walk(root, 0);
  return out;
}
