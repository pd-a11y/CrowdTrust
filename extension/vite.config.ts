import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { defineConfig, loadEnv, type Plugin } from 'vite';
import { alias, checkUrl, clientEnv, rootDir, sharedDir } from '../shared/vite/vite-base.mjs';
import { manifest } from './manifest';

const iconNames = ['icon-16', 'icon-32', 'icon-48', 'icon-128', ...['fake', 'uncertain', 'real'].flatMap((b) => [`toolbar-${b}-16`, `toolbar-${b}-32`])];

function extensionFiles(apiBaseUrl: string, publicKey: string): Plugin {
  return {
    name: 'crowdtrust-extension-files',
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'manifest.json', source: JSON.stringify(manifest(apiBaseUrl, publicKey), null, 2) });
      for (const name of iconNames) {
        this.emitFile({ type: 'asset', fileName: `icons/${name}.png`, source: readFileSync(`${sharedDir}ui/assets/icons/extension/${name}.png`) });
      }
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, rootDir, 'VITE_');
    const apiBaseUrl = checkUrl('VITE_API_BASE_URL', (mode !== 'test' && env.VITE_API_BASE_URL) || (mode !== 'production' ? 'http://localhost:4010' : ''), mode);
  return {
    envDir: rootDir,
    resolve: { alias },
    define: clientEnv(env, mode),
    plugins: [extensionFiles(apiBaseUrl, env.VITE_EXTENSION_PUBLIC_KEY ?? '')],
    build: {
      sourcemap: mode !== 'production',
      rollupOptions: {
        input: {
          sidepanel: resolve(import.meta.dirname, 'sidepanel.html'),
          background: resolve(import.meta.dirname, 'src/background/index.ts'),
        },
        output: { entryFileNames: (chunk) => (chunk.name === 'background' ? 'background.js' : 'assets/[name]-[hash].js') },
      },
    },
    test: { globals: true, environment: 'jsdom', include: ['src/**/*.test.ts'] },
  };
});
