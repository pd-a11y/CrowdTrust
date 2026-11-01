import { config } from '@shared/config';
import { h } from '@shared/ui/h';
import { draftOf, verdict } from '@shared/ui/parts';
import { icon } from '@shared/ui/icons';
import { api, PENDING, startSite } from '../site';
import { HOME_ERROR, webPostHeader } from '../view';

startSite('home');

/** 21b: the input stays in the field, with the message under it. */
const error = sessionStorage.getItem(HOME_ERROR);
if (error) {
  sessionStorage.removeItem(HOME_ERROR);
  const { text, key, rest } = JSON.parse(error) as { text: string; key?: string; rest?: string };
  const box = document.querySelector<HTMLTextAreaElement>('#paste')!;
  box.value = text;
  if (key) showError(box, key, rest ?? '');
}

function showError(box: HTMLTextAreaElement, key: string, rest: string) {
  box.setAttribute('aria-invalid', 'true');
  box.setAttribute('aria-describedby', 'paste-error');
  box.after(h('p', { class: 'ct-alert', id: 'paste-error', role: 'alert' }, icon('info-fill'), h('span', null, h('span', { class: 'ct-status__key' }, key), ` ${rest}`)));
}

document.querySelector('form.ct-hero__card')?.addEventListener('submit', (e) => {
  e.preventDefault();
  const text = (document.querySelector<HTMLTextAreaElement>('#paste')?.value ?? '').trim();
  if (!text) return;
  sessionStorage.setItem(PENDING, text);
  location.assign('result.html');
});

/** G14: the example is a live post, hidden when it can't be read. */
async function example() {
  if (!config.examplePostId) return;
  const result = await api.getPost(config.examplePostId).catch(() => null);
  const box = document.querySelector('.ct-example');
  if (!result?.score || !box) return;
  box.append(
    webPostHeader(draftOf(result.post), false),
    h('div', { class: 'ct-example__result' }, verdict(result, null, 'h3'), h('button', { class: 'ct-button', type: 'button', onclick: () => location.assign(`result.html?post=${encodeURIComponent(result.post.post_id)}`) }, 'Try this example')),
  );
  box.closest('section')?.removeAttribute('hidden');
  window.CT.glide(box.querySelector('.ct-strip'));
}

void example();
