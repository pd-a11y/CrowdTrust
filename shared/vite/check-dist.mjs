// Fails a production build that still holds test-only code (fake sign-in, the mock API).
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

const banned = ['mock-token-', 'localhost:4010', '/__mock/'];
const dir = process.argv[2];
const files = (d) => readdirSync(d).flatMap((f) => (statSync(join(d, f)).isDirectory() ? files(join(d, f)) : [join(d, f)]));
const found = files(dir).filter((f) => /\.(js|html|json)$/.test(f)).flatMap((f) => banned.filter((b) => readFileSync(f, 'utf8').includes(b)).map((b) => `${f}: ${b}`));
if (found.length) {
  console.error(`Test-only code in the production build:\n${found.join('\n')}`);
  process.exit(1);
}
