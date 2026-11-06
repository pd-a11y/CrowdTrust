// Development and tests only: renders one panel state from the fixtures (not in the production build).
import '@ui/tokens.css';
import '@ui/components.css';
import '@ui/js/ct.js';
import '@shared/styles/fixes.css';
import { renderView } from '@shared/panel/view';
import { links, on, sheetOn, sheets, states } from '@shared/test/states';
import { openSheet, renderSheet } from '@shared/ui/sheets';

const params = new URLSearchParams(location.search);
const name = params.get('state') ?? '';
const withSheet = sheets[name];
const view = states[name] ?? withSheet?.view;
if (view) {
  const panel = renderView(view, on, links);
  document.body.append(panel);
  window.CT.glide(document.querySelector('.ct-strip'));
  if (params.has('live')) window.CT.progress(document.querySelector('.ct-progress'), { elapsed: 0 });
  if (withSheet) {
    if (withSheet.menu) panel.querySelector('[aria-label="Menu"]')?.setAttribute('aria-expanded', 'true');
    const dialog = openSheet(panel, renderSheet(withSheet.sheet, sheetOn, links), () => dialog.close());
    // The screens are drawn at rest, with nothing focused; showModal() would focus the first control and show its tooltip.
    (document.activeElement as HTMLElement | null)?.blur();
    const password = dialog.querySelector<HTMLInputElement>('#password');
    if (password) password.value = 'samplepassword';
  }
}
document.documentElement.dataset.ready = 'true';
