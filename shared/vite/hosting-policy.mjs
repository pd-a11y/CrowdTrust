// The website's content security policy, as firebase.json gives it to Firebase Hosting (system design 4.1.7,
// table 4.6), and the checks that a built page fits it. Node built-ins only: shared/ has no node_modules.
import { createHash } from 'node:crypto';

/** The tokens infra/config.py fills at deployment: the API's origin (connect-src) and the sign-in domain (frame-src). */
export const API_ORIGIN_TOKEN = '__API_ORIGIN__';
export const AUTH_DOMAIN_TOKEN = '__AUTH_DOMAIN__';

/** The headers Hosting sends with the site's own pages: those for every path, then those for `/`. */
export function pageHeaders(firebase) {
  const entries = firebase.hosting.headers.filter((entry) => entry.source === '**' || entry.source === '/');
  return Object.fromEntries(entries.flatMap((entry) => entry.headers.map(({ key, value }) => [key, value])));
}

/** The policy's text, from firebase.json's text. */
export function policyOf(firebaseText) {
  const policy = pageHeaders(JSON.parse(firebaseText))['Content-Security-Policy'];
  if (!policy) throw new Error('firebase.json has no Content-Security-Policy for /');
  return policy;
}

/** The policy with its two tokens filled: the API's origin, and the sign-in domain as a bare host name. */
export function fillPolicy(policy, apiOrigin, authDomain) {
  return policy.replaceAll(API_ORIGIN_TOKEN, apiOrigin).replaceAll(AUTH_DOMAIN_TOKEN, authDomain);
}

/** Directive name -> its sources, e.g. 'script-src' -> ["'self'", "'sha256-…'"]. */
export function directives(policy) {
  const parsed = new Map();
  for (const part of policy.split(';')) {
    const [name, ...sources] = part.trim().split(/\s+/);
    if (name) parsed.set(name, sources);
  }
  return parsed;
}

/** The source that lets an inline script run: the base64 sha256 of its exact text. */
export const scriptHash = (text) => `'sha256-${createHash('sha256').update(text, 'utf8').digest('base64')}'`;

// An address in the page is the site's own when it resolves to the page's origin; any made-up origin will do.
const SITE = 'https://site.invalid/';
const sameOrigin = (address) => new URL(address, SITE).origin === new URL(SITE).origin;

/** The value of one attribute in a tag's attribute text, or null. */
function attribute(attrs, name) {
  const match = new RegExp(`(?:^|\\s)${name}\\s*=\\s*("([^"]*)"|'([^']*)'|([^\\s>]+))`, 'i').exec(attrs);
  return match ? (match[2] ?? match[3] ?? match[4]) : null;
}

/**
 * What in a built page the policy would block, one line each; empty when the page fits. Inline scripts need their
 * hash in script-src; scripts and stylesheets come from the site itself; the page has no <style> element, no inline
 * event handler and no style attribute (the policy allows style attributes only for the ones scripts set).
 */
export function pageProblems(html, policy) {
  const allowed = directives(policy).get('script-src') ?? [];
  const problems = [];
  for (const [, attrs, text] of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
    const src = attribute(attrs, 'src');
    if (src !== null && !sameOrigin(src)) problems.push(`a script from another site: ${src}`);
    if (src === null && !allowed.includes(scriptHash(text))) problems.push(`an inline script not in script-src; add ${scriptHash(text)}`);
  }
  for (const [, attrs] of html.matchAll(/<link\b([^>]*)>/gi)) {
    const href = attribute(attrs, 'href');
    if (href !== null && !sameOrigin(href)) problems.push(`a link to another site: ${href}`);
  }
  if (/<style\b/i.test(html)) problems.push('a <style> element');
  // Inside tags only, so the words of the page never count.
  for (const [tag] of html.matchAll(/<[a-z][^>]*>/gi)) {
    if (/\son[a-z]+\s*=/i.test(tag)) problems.push(`an inline event handler: ${tag}`);
    if (/\sstyle\s*=/i.test(tag)) problems.push(`a style attribute: ${tag}`);
  }
  return problems;
}
