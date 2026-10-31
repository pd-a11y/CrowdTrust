import { manifest } from '../manifest';

test('asks only for X and the API origin', () => {
  const m = manifest('https://api.example.test/v1', '');
  expect(m.host_permissions).toEqual(['https://x.com/*', 'https://twitter.com/*', 'https://api.example.test/*']);
  expect(m).not.toHaveProperty('key');
});
