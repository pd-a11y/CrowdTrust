export const API_ORIGIN_TOKEN: string;
export const AUTH_DOMAIN_TOKEN: string;
export function pageHeaders(firebase: { hosting: { headers: { source: string; headers: { key: string; value: string }[] }[] } }): Record<string, string>;
export function policyOf(firebaseText: string): string;
export function fillPolicy(policy: string, apiOrigin: string, authDomain: string): string;
export function directives(policy: string): Map<string, string[]>;
export function scriptHash(text: string): string;
export function pageProblems(html: string, policy: string): string[];
