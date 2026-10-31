import { config } from '@shared/config';
import { h } from '@shared/ui/h';
import { draftOf, verdict } from '@shared/ui/parts';
import { api, PENDING, startSite } from '../site';
import { webPostHeader } from '../view';

startSite('home');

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
