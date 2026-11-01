// Makes the key that fixes the extension ID (manifest "key"). Usage: npm run key -- <private key path outside the repository>
import { createHash, generateKeyPairSync } from 'node:crypto';
import { existsSync, writeFileSync } from 'node:fs';
import { relative, resolve } from 'node:path';

const out = process.argv[2];
const repo = resolve(import.meta.dirname, '../..');
if (!out) throw new Error('Give a path for the private key, outside the repository.');
const target = resolve(out);
if (!relative(repo, target).startsWith('..')) throw new Error('The private key must be stored outside the repository.');
if (existsSync(target)) throw new Error(`${target} exists already.`);

const { publicKey, privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
const der = publicKey.export({ type: 'spki', format: 'der' });
const id = [...createHash('sha256').update(der).digest('hex').slice(0, 32)].map((c) => String.fromCharCode(97 + parseInt(c, 16))).join('');

writeFileSync(target, privateKey.export({ type: 'pkcs8', format: 'pem' }), { mode: 0o600 });
console.log(`Private key saved to ${target}. Keep it there; never commit it.\n`);
console.log(`VITE_EXTENSION_PUBLIC_KEY=${der.toString('base64')}\n`);
console.log(`Extension ID: ${id}`);
console.log(`OAuth redirect URI: https://${id}.chromiumapp.org/`);
console.log(`Firebase authorized domain: chrome-extension://${id}`);
