// @vitest-environment node
import { readFileSync } from 'node:fs';
import openapiTS, { astToString } from 'openapi-typescript';
import { specPath } from './spec';

test('shared/src/api/schema.d.ts is current (npm run api:types)', async () => {
  const generated = astToString(await openapiTS(specPath, { defaultNonNullable: false }));
  const committed = readFileSync(new URL('../../../shared/src/api/schema.d.ts', import.meta.url), 'utf8');
  expect(committed).toContain(generated.trim());
});
