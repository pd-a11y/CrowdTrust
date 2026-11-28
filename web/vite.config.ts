import { resolve } from 'node:path';
import { defineConfig, loadEnv } from 'vite';
import { alias, clientEnv, rootDir } from '../shared/vite/vite-base.mjs';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, rootDir, 'VITE_');
  return {
    envDir: rootDir,
    resolve: { alias },
    define: clientEnv(env, mode),
    server: { port: 5173, strictPort: true, fs: { allow: [rootDir] } },
    build: {
      rollupOptions: {
        input: Object.fromEntries(['index', 'result', 'how-it-works', 'privacy', 'account', 'needs-votes', 'new-password'].map((n) => [n, resolve(import.meta.dirname, `${n}.html`)])),
      },
    },
    test: {
      globals: true,
      environment: 'jsdom',
      dir: rootDir,
      include: ['web/src/**/*.test.ts', 'shared/src/**/*.test.ts'],
      env: { TZ: 'Asia/Kuala_Lumpur' },
    },
  };
});
