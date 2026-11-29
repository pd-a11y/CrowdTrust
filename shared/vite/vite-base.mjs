// Vite settings both apps share. Node built-ins only: shared/ has no node_modules.
import { fileURLToPath } from 'node:url';

// Forward slashes: Vite's aliases don't resolve Windows backslash paths.
const dir = (relative) => fileURLToPath(new URL(relative, import.meta.url)).replaceAll('\\', '/');

export const sharedDir = dir('..');
export const rootDir = dir('../..');

export const alias = {
  '@shared': `${sharedDir}src`,
  '@ui': `${sharedDir}ui`,
};

// NFR-SC-4: https only; http://localhost only outside production.
export function checkUrl(name, url, mode) {
  if (!url) throw new Error(`${name} is not set (see .env.example).`);
  const { protocol, hostname } = new URL(url);
  const local = hostname === 'localhost' || hostname === '127.0.0.1';
  if (protocol === 'https:' || (local && mode !== 'production')) return url;
  throw new Error(`${name} must be https:// in ${mode} builds.`);
}

/**
 * The commit a build was made from, for the website's version (system design 4.1.3): its first seven characters, from
 * GITHUB_SHA, which GitHub Actions sets in every run; `dev` for a build made elsewhere, and `test` in tests.
 */
export function buildCommit(mode, sha = process.env.GITHUB_SHA) {
  if (mode === 'test') return 'test';
  return sha ? sha.slice(0, 7) : 'dev';
}

/** Values compiled into the client, with local defaults outside production. Tests always use the mock. */
export function clientEnv(fromFile, mode) {
  const local = mode !== 'production';
  const env = mode === 'test' ? {} : fromFile;
  const values = {
    VITE_BUILD_COMMIT: buildCommit(mode),
    VITE_API_BASE_URL: checkUrl('VITE_API_BASE_URL', env.VITE_API_BASE_URL || (local ? 'http://localhost:4010' : ''), mode),
    VITE_WEB_BASE_URL: checkUrl('VITE_WEB_BASE_URL', env.VITE_WEB_BASE_URL || (local ? 'http://localhost:5173' : ''), mode),
    VITE_AUTH_MODE: env.VITE_AUTH_MODE || (local ? 'fake' : ''),
    VITE_EXAMPLE_POST_ID: env.VITE_EXAMPLE_POST_ID || (local ? 'x:1845000000000000000' : ''),
  };
  return Object.fromEntries(Object.entries(values).map(([k, v]) => [`import.meta.env.${k}`, JSON.stringify(v)]));
}
