// The check a production build of the website runs against the content security policy in firebase.json
// (system design 4.1.7, table 4.6): pages made up here, the policy and check-dist.mjs as they are.
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { directives, fillPolicy, pageProblems, policyOf, scriptHash } from './hosting-policy.mjs';

const firebaseFile = resolve(import.meta.dirname, '../../firebase.json');
const policy = policyOf(readFileSync(firebaseFile, 'utf8'));
// The home's head script as web/index.html has it: its hash must be in the policy.
const headScript = /<script>([\s\S]*?)<\/script>/.exec(readFileSync(resolve(import.meta.dirname, '../../web/index.html'), 'utf8'))![1]!;

/** A built page as Vite writes one, with `head` added to its head. */
const page = (head = '') => `<!doctype html><html><head>
<script type="module" crossorigin src="/assets/index-abc.js"></script>
<link rel="modulepreload" crossorigin href="/assets/site-abc.js">
<link rel="stylesheet" crossorigin href="/assets/site-abc.css">${head}
</head><body><a href="https://chromewebstore.google.com/">Get the Chrome extension</a><p>Click on Check, style it.</p></body></html>`;

describe('a built page under the policy', () => {
  test('fits when its scripts and stylesheets are the site’s own and its inline script is hashed', () => {
    expect(pageProblems(page(`<script>${headScript}</script>`), policy)).toEqual([]);
  });

  test('an inline script that is not in script-src fails, and the message names the hash to add', () => {
    const problems = pageProblems(page('<script>document.title = "changed"</script>'), policy);
    expect(problems).toEqual([`an inline script not in script-src; add ${scriptHash('document.title = "changed"')}`]);
    expect(problems[0]).toMatch(/'sha256-[A-Za-z0-9+/]+=*'$/);
  });

  test('the hash is of the script’s exact text, as a browser takes it: a space around it makes another script', () => {
    expect(scriptHash('alert(1)')).toBe("'sha256-bhHHL3z2vDgxUt0W3dWQOrprscmda2Y5pLsLg4GF+pI='");
    expect(scriptHash(' alert(1) ')).toBe("'sha256-PbncaE8Y5xNlxvhAoWjU+8lt4Dz3+/OZMt+ToTPg/Rs='");
    const padded = `\n${headScript}\n`;
    expect(pageProblems(page(`<script>${padded}</script>`), policy)).toEqual([`an inline script not in script-src; add ${scriptHash(padded)}`]);
  });

  test('a script or a stylesheet from another site fails', () => {
    expect(pageProblems(page('<script src="https://cdn.example.com/x.js"></script>'), policy)).toEqual(['a script from another site: https://cdn.example.com/x.js']);
    expect(pageProblems(page('<link rel="stylesheet" href="//cdn.example.com/x.css">'), policy)).toEqual(['a link to another site: //cdn.example.com/x.css']);
  });

  test('a <style> element, an inline event handler or a style attribute fails', () => {
    expect(pageProblems(page('<style>body { color: red }</style>'), policy)).toEqual(['a <style> element']);
    expect(pageProblems(page('</head><body><button onclick="go()">Check</button>'), policy)).toEqual(['an inline event handler: <button onclick="go()">']);
    expect(pageProblems(page('</head><body><p style="width: 10%">'), policy)).toEqual(['a style attribute: <p style="width: 10%">']);
  });
});

describe('the policy', () => {
  test('is read from the headers of /, and its two tokens are filled', () => {
    const filled = directives(fillPolicy(policy, 'https://api.example.com', 'crowdtrust.example.com'));
    expect(filled.get('default-src')).toEqual(["'self'"]);
    expect(filled.get('connect-src')).toContain('https://api.example.com');
    expect(filled.get('frame-src')).toEqual(['https://crowdtrust.example.com']);
  });
});

describe('check-dist.mjs', () => {
  const run = (...args: string[]) => spawnSync(process.execPath, [resolve(import.meta.dirname, 'check-dist.mjs'), ...args], { encoding: 'utf8' });
  let dir = '';
  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), 'ct-dist-'));
  });
  afterEach(() => rmSync(dir, { recursive: true, force: true }));

  test('with --policy, fails a page the policy would block and names the hash; without it, the policy is not read', () => {
    writeFileSync(join(dir, 'index.html'), page('<script>alert(1)</script>'));
    const checked = run(dir, '--policy', firebaseFile);
    expect(checked.status).toBe(1);
    expect(checked.stderr).toContain(`index.html: an inline script not in script-src; add ${scriptHash('alert(1)')}`);
    // The extension's build: test-only strings only.
    expect(run(dir).status).toBe(0);
  });

  test('with --policy, passes a page that fits', () => {
    writeFileSync(join(dir, 'index.html'), page(`<script>${headScript}</script>`));
    expect(run(dir, '--policy', firebaseFile).status).toBe(0);
  });

  test('with --policy, fails a page in a folder: Hosting sends the policy with / and /*.html only', () => {
    mkdirSync(join(dir, 'guide'));
    writeFileSync(join(dir, 'guide', 'index.html'), page(`<script>${headScript}</script>`));
    const checked = run(dir, '--policy', firebaseFile);
    expect(checked.status).toBe(1);
    expect(checked.stderr).toContain('Pages in a folder');
    expect(checked.stderr).toContain(join(dir, 'guide', 'index.html'));
    expect(run(dir).status).toBe(0);
  });
});
