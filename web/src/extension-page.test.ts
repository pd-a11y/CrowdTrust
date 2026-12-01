import { readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

// The page on getting the extension, installed by hand while it isn't in the Chrome Web Store: every page's footer leads
// there, and it offers the package the deployment puts beside the pages (.github/workflows/cd.yml).
const dir = resolve(import.meta.dirname, '..');
const pages = readdirSync(dir).filter((file) => file.endsWith('.html') && file !== 'harness.html');
const load = (file: string) => new DOMParser().parseFromString(readFileSync(resolve(dir, file), 'utf8'), 'text/html');

test.each(pages)('the footer of %s leads to the page on getting the extension', (file) => {
  const links = Array.from(load(file).querySelectorAll('.ct-footer a'), (a) => [a.textContent, a.getAttribute('href')]);
  expect(links).toEqual([
    ['Privacy', 'privacy.html'],
    ['Get the Chrome extension', 'extension.html'],
  ]);
});

test('it offers the package beside the pages, to be saved', () => {
  const link = load('extension.html').querySelector('#install + ol a')!;
  expect([link.textContent, link.getAttribute('href'), link.hasAttribute('download')]).toEqual(['Download the extension', 'crowdtrust-extension.zip', true]);
});

test('its list has each of its headings, in order', () => {
  const page = load('extension.html');
  const listed = Array.from(page.querySelectorAll('.ct-toc a'), (a) => [a.getAttribute('href'), a.textContent]);
  const headings = Array.from(page.querySelectorAll('.ct-article h2'), (h2) => [`#${h2.id}`, h2.textContent]);
  expect(headings).toHaveLength(4);
  expect(listed).toEqual(headings);
});
