import { manifest } from '../manifest';

test('asks only for X and the API origin', () => {
  const m = manifest('https://api.example.test/v1', '');
  expect(m.host_permissions).toEqual(['https://x.com/*', 'https://twitter.com/*', 'https://api.example.test/*']);
  expect(m).not.toHaveProperty('key');
});

test('the four permissions of system design 4.1.7, and no content security policy of its own', () => {
  const m = manifest('https://api.example.test/v1', '');
  expect(m.permissions).toEqual(['sidePanel', 'contextMenus', 'storage', 'identity']);
  // MV3's default policy allows no remote code and leaves fetch to the API origin alone.
  expect(m).not.toHaveProperty('content_security_policy');
});

test('every API route the panel calls, Which words mattered among them, is under the API origin’s host permission', () => {
  const m = manifest('https://api.example.test/v1', '');
  const covered = (url: string) =>
    (m.host_permissions ?? []).some((p) => new RegExp(`^${p.replace(/[.?+^$()[\]{}|\\]/g, '\\$&').replaceAll('*', '.*')}$`).test(url));
  for (const path of ['checks', 'checks/chk_1', 'posts/x%3A1/explanation', 'posts/x%3A1/history', 'posts/x%3A1/vote', 'me/votes']) {
    expect(covered(`https://api.example.test/v1/${path}`), path).toBe(true);
  }
  expect(covered('https://other.example.test/v1/checks')).toBe(false);
});
