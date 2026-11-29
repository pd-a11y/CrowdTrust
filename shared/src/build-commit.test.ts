import { buildCommit, clientEnv } from '../vite/vite-base.mjs';

test('a build names the first seven characters of its commit (system design 4.1.3)', () => {
  expect(buildCommit('production', '1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b')).toBe('1a2b3c4');
});

test('a build without a commit is `dev`, and a test build is always `test`', () => {
  expect(buildCommit('development', '')).toBe('dev');
  expect(buildCommit('test', '1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b')).toBe('test');
});

test('the commit is compiled in with the other values', () => {
  expect(clientEnv({}, 'test')['import.meta.env.VITE_BUILD_COMMIT']).toBe('"test"');
});
