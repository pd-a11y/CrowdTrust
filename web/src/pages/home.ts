// 21 Home: the box, its messages and the check, which runs here (21b, 21c), and the example, which plays its check once.
// Sign in's dialogs open over it (27 to 27g).
import { config } from '@shared/config';
import { drawable } from '@shared/model/known';
import { Example } from '../example';
import { Hero } from '../hero';
import { api, openResult, PENDING, startSite } from '../site';
import { HOME_ERROR, type HomeMessage } from '../view';

const flow = startSite('home');

const take = (key: string) => {
  const value = sessionStorage.getItem(key);
  sessionStorage.removeItem(key);
  return value;
};

// The page opens at 21, or at a later moment: sent back from the result page with a message for the box (21b), or from
// 22b's Check this post with a link to check (21c). The example is drawn at rest at a later moment.
const error = take(HOME_ERROR);
const pending = take(PENDING);
const example = new Example(document.querySelector('.ct-example')!, error !== null || pending !== null);
const hero = new Hero({
  form: document.querySelector<HTMLFormElement>('form.ct-hero__card')!,
  api,
  whenClear: (draw) => flow.whenClear(draw),
  onResult: openResult,
  onLeave: () => example.rest(),
});

// A dialog over the page (27 to 27g) is a later moment too: the example is at rest under it.
new MutationObserver((records) => {
  if (records.some((r) => Array.from(r.addedNodes).some((n) => n instanceof HTMLDialogElement))) example.rest();
}).observe(document.body, { childList: true });

if (error) {
  const { text, key, rest, invalid } = JSON.parse(error) as { text?: string } & Partial<HomeMessage>;
  hero.box.value = text ?? '';
  if (key) hero.show({ key, rest: rest ?? '', invalid: invalid ?? true });
} else if (pending) {
  hero.box.value = pending;
  hero.submit();
}

// A full-page sign-in with Google (4.1.7) takes the page while a check runs, or while its answer waits under the dialog:
// the home that comes back checks the post again.
addEventListener('pagehide', () => {
  if (flow.away && hero.checking) sessionStorage.setItem(PENDING, hero.box.value);
});

// Back from the result page, a page kept in the browser's cache would still be checking: it shows the box, with its text.
addEventListener('pageshow', (e) => {
  if (e.persisted && hero.checking) hero.cancel();
});

/** The example is a live post: Sample B's result, which Try this example opens; hidden when it can't be read or drawn. */
async function loadExample() {
  if (!config.examplePostId) return;
  const result = await api.getPost(config.examplePostId).catch(() => null);
  if (!result?.score || !drawable(result)) return;
  example.show(result, () => openResult(result));
}

void loadExample();
