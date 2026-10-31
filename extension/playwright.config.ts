import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: 'tests',
  forbidOnly: !!process.env.CI,
  workers: 1,
  reporter: [['list'], ['html', { open: 'never' }]],
  snapshotPathTemplate: 'reference-screens/{arg}{ext}',
  webServer: { command: 'node ../shared/mock/server.ts', url: 'http://localhost:4010/__mock/scenario?name=normal', env: { MOCK_DELAY_MS: '300' }, reuseExistingServer: !process.env.CI },
});
