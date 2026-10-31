import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: 'tests',
  fullyParallel: true,
  workers: process.env.CI ? 2 : undefined,
  forbidOnly: !!process.env.CI,
  reporter: [['list'], ['html', { open: 'never' }]],
  snapshotPathTemplate: 'reference-screens/{arg}{ext}',
  use: { baseURL: 'http://localhost:5173', reducedMotion: 'reduce', timezoneId: 'Asia/Kuala_Lumpur', locale: 'en-GB' },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    // NFR-CP-2, Safari: `npx playwright install webkit`, then CT_WEBKIT=1 npm run test:e2e.
    ...(process.env.CT_WEBKIT ? [{ name: 'webkit', testMatch: 'pages.spec.ts', use: { ...devices['Desktop Safari'] } }] : []),
  ],
  webServer: [
    { command: 'npx vite --mode test', url: 'http://localhost:5173', reuseExistingServer: !process.env.CI },
    { command: 'node ../shared/mock/server.ts', url: 'http://localhost:4010/__mock/scenario?name=normal', env: { MOCK_DELAY_MS: '300' }, reuseExistingServer: !process.env.CI },
  ],
});
