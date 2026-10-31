import { isXPost, toRequest } from './input';

test('links and text', () => {
  expect(toRequest('  https://x.com/sample_city_news/status/1845000000000000000?s=20 ')).toEqual({ url: 'https://x.com/sample_city_news/status/1845000000000000000?s=20' });
  expect(toRequest('https://www.facebook.com/some/post')).toEqual({ url: 'https://www.facebook.com/some/post' });
  expect(toRequest('Buses are free https://example.com')).toEqual({ text: 'Buses are free https://example.com' });
  expect(toRequest('   ')).toBeNull();
});

test('recognises X and Twitter post links', () => {
  expect(isXPost('https://twitter.com/a_b/status/1')).toBe(true);
  expect(isXPost('https://x.com/home')).toBe(false);
});
