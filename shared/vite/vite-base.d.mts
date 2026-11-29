export const sharedDir: string;
export const rootDir: string;
export const alias: Record<string, string>;
export function checkUrl(name: string, url: string, mode: string): string;
export function buildCommit(mode: string, sha?: string): string;
export function clientEnv(env: Record<string, string>, mode: string): Record<string, string>;
