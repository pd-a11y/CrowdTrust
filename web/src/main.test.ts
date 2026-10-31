import { config } from '@shared/config';

test('reads the mock API in tests', () => {
  expect(config.apiBaseUrl).toBe('http://localhost:4010');
});
