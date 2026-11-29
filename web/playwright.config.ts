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
    { name: 'chromium', testIgnore: 'csp.spec.ts', use: { ...devices['Desktop Chrome'] } },
    // 4.1.7, table 4.6: the built site, served with firebase.json's headers (vite.config.ts, preview).
    { name: 'csp', testMatch: 'csp.spec.ts', use: { ...devices['Desktop Chrome'], baseURL: 'http://localhost:4173' } },
    // NFR-CP-2, Safari: `npx playwright install webkit`, then CT_WEBKIT=1 npm run test:e2e.
    ...(process.env.CT_WEBKIT ? [{ name: 'webkit', testMatch: 'pages.spec.ts', use: { ...devices['Desktop Safari'] } }] : []),
  ],
  webServer: [
    { command: 'npx vite --mode test', url: 'http://localhost:5173', reuseExistingServer: !process.env.CI },
    { command: 'node ../shared/mock/server.ts', url: 'http://localhost:4010/__mock/scenario?name=normal', env: { MOCK_DELAY_MS: '300' }, reuseExistingServer: !process.env.CI },
    // The test build (the mock, the fake sign-in) in a folder of its own, so it never stands in for the production one.
    { command: 'npx vite build --mode test --outDir dist-test && npx vite preview --mode test --outDir dist-test', url: 'http://localhost:4173', reuseExistingServer: !process.env.CI, timeout: 120_000 },
  ],
});
