import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { defineConfig, loadEnv } from 'vite';
import { alias, clientEnv, rootDir } from '../shared/vite/vite-base.mjs';
import { fillPolicy, pageHeaders, policyOf } from '../shared/vite/hosting-policy.mjs';

/**
 * The headers firebase.json gives the site's pages, for the test build served by `vite preview --mode test`
 * (tests/csp.spec.ts): the API is the mock, so its origin stands where the real API's does, and the sign-in domain
 * is localhost.
 */
function hostingHeaders() {
  const firebase = readFileSync(resolve(rootDir, 'firebase.json'), 'utf8');
  return { ...pageHeaders(JSON.parse(firebase)), 'Content-Security-Policy': fillPolicy(policyOf(firebase), 'http://localhost:4010', 'localhost') };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, rootDir, 'VITE_');
  return {
    envDir: rootDir,
    resolve: { alias },
    define: clientEnv(env, mode),
    server: { port: 5173, strictPort: true, fs: { allow: [rootDir] } },
    preview: { port: 4173, strictPort: true, headers: mode === 'test' ? hostingHeaders() : undefined },
    build: {
      rollupOptions: {
        input: Object.fromEntries(['index', 'result', 'how-it-works', 'privacy', 'extension', 'account', 'needs-votes', 'new-password'].map((n) => [n, resolve(import.meta.dirname, `${n}.html`)])),
      },
    },
    test: {
      globals: true,
      environment: 'jsdom',
      dir: rootDir,
      include: ['web/src/**/*.test.ts', 'shared/src/**/*.test.ts', 'shared/vite/**/*.test.ts'],
      env: { TZ: 'Asia/Kuala_Lumpur' },
    },
  };
});
