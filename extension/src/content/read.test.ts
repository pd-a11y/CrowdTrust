import { readArticle, readPagePost } from './read';

// Shape of X's post markup (sample data, no real user data).
const article = (handle: string, id: string, text: string) => `
  <article data-testid="tweet">
    <div><a href="/${handle}"><span>@${handle}</span></a>
    <a href="/${handle}/status/${id}"><time datetime="2026-10-12T08:30:00.000Z">Oct 12</time></a></div>
    <div data-testid="tweetText" lang="en"><span>${text}</span></div>
    <a href="/${handle}/status/${id}/analytics">Views</a>
  </article>`;

beforeEach(() => {
  document.body.innerHTML = article('sample_city_news', '1845000000000000000', 'From next month all city buses\n  will be free on weekends.') + article('sample_reader', '1845000000000000002', 'A reply');
});

test('reads the post under the pointer', () => {
  const post = readArticle(document.querySelectorAll('article')[1]!);
  expect(post).toEqual({ url: 'https://x.com/sample_reader/status/1845000000000000002', page_text: 'A reply', handle: 'sample_reader', date: '2026-10-12T08:30:00.000Z' });
});

test('normalises whitespace and caps the text at 5,000 characters', () => {
  expect(readArticle(document.querySelector('article')!)?.page_text).toBe('From next month all city buses will be free on weekends.');
  document.querySelector('[data-testid="tweetText"]')!.textContent = 'a'.repeat(6000);
  expect(readArticle(document.querySelector('article')!)?.page_text).toHaveLength(5000);
});

test('on a post page, picks the post in the address bar', () => {
  history.replaceState(null, '', '/sample_reader/status/1845000000000000002');
  expect(readPagePost(document)?.handle).toBe('sample_reader');
  history.replaceState(null, '', '/home');
  expect(readPagePost(document)).toBeNull();
});
