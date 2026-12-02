// Run from frontend: node scripts/sync-template-catalog.mjs [--check]
import { readFileSync, writeFileSync } from 'node:fs';
const input = new URL('../../backend/services/worker/src/worker/render/catalog.json', import.meta.url);
const output = new URL('../src/features/p1-local/template-catalog.ts', import.meta.url);
const entries = JSON.parse(readFileSync(input, 'utf8'));
const creative = JSON.parse(readFileSync(new URL('../../backend/services/worker/src/worker/render/creative_templates.json', import.meta.url), 'utf8'));
entries.push(...creative.templates.map(t => ({id:t.id,name:t.name,use:t.description,badge:t.category})));
const content = '// Generated from worker/render/catalog.json. Run node scripts/sync-template-catalog.mjs\n'
  + `export const TEMPLATE_CATALOG = ${JSON.stringify(entries, null, 2)} as const;\n\n`
  + 'export const DEFAULT_P1_TEMPLATE = "offset-shadow";\n\n'
  + 'export function resolveP1Template(id: string): typeof TEMPLATE_CATALOG[number]["id"] {\n'
  + '  return TEMPLATE_CATALOG.find(item => item.id === id)?.id ?? DEFAULT_P1_TEMPLATE;\n}\n';
if (process.argv.includes('--check')) {
  if (readFileSync(output, 'utf8').replaceAll('\r\n', '\n') !== content) {
    throw new Error('Template catalog out of sync. Run node scripts/sync-template-catalog.mjs');
  }
} else writeFileSync(output, content);
