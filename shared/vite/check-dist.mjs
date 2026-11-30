// Fails a production build that still holds test-only code (fake sign-in, the mock API). With `--policy firebase.json`
// (the website's build only: the extension has no hosting policy), it also fails a page the content security policy
// in that file would block (system design 4.1.7, table 4.6), and names the hash an inline script needs; and a page
// the policy would not reach.
//   node check-dist.mjs <dist> [--policy <firebase.json>]
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, sep } from 'node:path';
import { pageProblems, policyOf } from './hosting-policy.mjs';

const banned = ['mock-token-', 'localhost:4010', '/__mock/'];
const [dir, flag, policyFile] = process.argv.slice(2);
const files = (d) => readdirSync(d).flatMap((f) => (statSync(join(d, f)).isDirectory() ? files(join(d, f)) : [join(d, f)]));
const found = files(dir).filter((f) => /\.(js|html|json)$/.test(f)).flatMap((f) => banned.filter((b) => readFileSync(f, 'utf8').includes(b)).map((b) => `${f}: ${b}`));
if (found.length) {
  console.error(`Test-only code in the production build:\n${found.join('\n')}`);
  process.exit(1);
}

if (flag === '--policy') {
  const policy = policyOf(readFileSync(policyFile, 'utf8'));
  const pages = files(dir).filter((f) => f.endsWith('.html'));
  // Hosting sends the policy with `/` and `/*.html` only (the sign-in's own pages under /__/auth/ must not get it),
  // so a page in a folder would be served without it.
  const unreached = pages.filter((f) => relative(dir, f).includes(sep));
  if (unreached.length) console.error(`Pages in a folder, where the content security policy in ${policyFile} is not sent:\n${unreached.join('\n')}`);
  const blocked = pages.flatMap((f) => pageProblems(readFileSync(f, 'utf8'), policy).map((p) => `${f}: ${p}`));
  if (blocked.length) console.error(`The content security policy in ${policyFile} would block:\n${blocked.join('\n')}`);
  if (unreached.length || blocked.length) process.exit(1);
}
