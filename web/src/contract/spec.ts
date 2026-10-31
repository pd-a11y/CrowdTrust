// Validators for the schemas in docs/api/openapi.yaml (JSON Schema 2020-12).
import { readFileSync } from 'node:fs';
import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import { parse } from 'yaml';

export const specPath = new URL('../../../docs/api/openapi.yaml', import.meta.url);
const spec = parse(readFileSync(specPath, 'utf8')) as { components: { schemas: Record<string, unknown> } };

const ajv = new Ajv2020({ strict: false, allErrors: true });
addFormats(ajv);
ajv.addSchema({ $id: 'api', components: spec.components });

export function validate(schema: string, value: unknown): string[] {
  const check = ajv.getSchema(`api#/components/schemas/${schema}`);
  if (!check) throw new Error(`No schema ${schema}`);
  return check(value) ? [] : (check.errors ?? []).map((e) => `${e.instancePath} ${e.message}`);
}
