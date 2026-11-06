import { config } from '@shared/config';
import { MAX_TEXT, toRequest } from '@shared/model/input';
import { ALERTS } from '@shared/panel/view';
import { h } from '@shared/ui/h';
import { draftOf, verdict } from '@shared/ui/parts';
import { icon } from '@shared/ui/icons';
import { api, PENDING, startSite } from '../site';
import { HOME_ERROR, webPostHeader, type HomeMessage } from '../view';

startSite('home');

const box = document.querySelector<HTMLTextAreaElement>('#paste')!;
const form = document.querySelector<HTMLFormElement>('form.ct-hero__card')!;

/** 21b, and 01b and 01c on the website: the input stays in the field, with the message under it. */
function showError({ key, rest }: HomeMessage) {
  clearError();
  box.setAttribute('aria-invalid', 'true');
  box.setAttribute('aria-describedby', 'paste-error');
  box.after(h('p', { class: 'ct-alert', id: 'paste-error', role: 'alert' }, icon('info-fill'), h('span', null, h('span', { class: 'ct-status__key' }, key), ` ${rest}`)));
}

/** Editing the box clears the message about it. */
function clearError() {
  box.removeAttribute('aria-invalid');
  box.removeAttribute('aria-describedby');
  document.getElementById('paste-error')?.remove();
}

const error = sessionStorage.getItem(HOME_ERROR);
if (error) {
  sessionStorage.removeItem(HOME_ERROR);
  const { text, key, rest } = JSON.parse(error) as { text: string; key?: string; rest?: string };
  box.value = text;
  if (key) showError({ key, rest: rest ?? '' });
}

box.addEventListener('input', clearError);
// Ctrl+Enter (Cmd+Enter on a Mac) checks from inside the box; Enter alone keeps adding lines to pasted text.
box.addEventListener('keydown', (e) => {
  if (e.key !== 'Enter' || !(e.ctrlKey || e.metaKey)) return;
  e.preventDefault();
  form.requestSubmit();
});

form.addEventListener('submit', (e) => {
  e.preventDefault();
  const request = toRequest(box.value);
  if (!request) return showError(ALERTS.empty);
  if (request.text && request.text.length > MAX_TEXT) return showError(ALERTS.too_long);
  sessionStorage.setItem(PENDING, box.value.trim());
  location.assign('result.html');
});

/** The example is a live post, hidden when it can't be read. */
async function example() {
  if (!config.examplePostId) return;
  const result = await api.getPost(config.examplePostId).catch(() => null);
  const example = document.querySelector('.ct-example');
  if (!result?.score || !example) return;
  example.append(
    webPostHeader(draftOf(result.post), false),
    h('div', { class: 'ct-example__result' }, verdict(result, null, 'h3'), h('button', { class: 'ct-button', type: 'button', onclick: () => location.assign(`result.html?post=${encodeURIComponent(result.post.post_id)}`) }, 'Try this example')),
  );
  example.closest('section')?.removeAttribute('hidden');
  window.CT.glide(example.querySelector('.ct-strip'));
}

void example();
