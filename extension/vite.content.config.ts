import { resolve } from 'node:path';
import { defineConfig } from 'vite';
import { alias } from '../shared/vite/vite-base.mjs';

// Content scripts load as classic scripts, so this entry is built alone as an IIFE.
export default defineConfig({
  resolve: { alias },
  build: {
    emptyOutDir: false,
    sourcemap: false,
    lib: { entry: resolve(import.meta.dirname, 'src/content/index.ts'), formats: ['iife'], name: 'crowdtrustContent', fileName: () => 'content.js' },
  },
});
