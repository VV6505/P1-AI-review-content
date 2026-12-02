import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { DEFAULT_P1_TEMPLATE, TEMPLATE_CATALOG, resolveP1Template } from '../src/features/p1-local/template-catalog.ts';
import { TEMPLATE_CAPABILITIES } from '../src/features/p1-local/modular-config.ts';
import { videoTemplates } from '../src/features/studio/model.ts';

test('every P1 template is selectable and has explicit capabilities', () => {
  const backend = JSON.parse(readFileSync(new URL('../../backend/services/worker/src/worker/render/catalog.json', import.meta.url), 'utf8'));
  const creative = JSON.parse(readFileSync(new URL('../../backend/services/worker/src/worker/render/creative_templates.json', import.meta.url), 'utf8'));
  backend.push(...creative.templates.map(t => ({id:t.id,name:t.name,use:t.description,badge:t.category})));
  assert.deepEqual(TEMPLATE_CATALOG, backend);
  const ids = TEMPLATE_CATALOG.map(item => item.id);
  assert.equal(new Set(ids).size, ids.length);
  for (const id of ids) {
    assert.ok(videoTemplates.some(item => item.id === id), `${id} missing from studio choices`);
    assert.ok(TEMPLATE_CAPABILITIES[id], `${id} missing capabilities`);
    assert.equal(resolveP1Template(id), id);
  }
});

test('unsupported and legacy styles resolve to the visible P1 default', () => {
  assert.ok(TEMPLATE_CATALOG.some(item => item.id === DEFAULT_P1_TEMPLATE));
  assert.equal(resolveP1Template('cinematic'), DEFAULT_P1_TEMPLATE);
  assert.equal(resolveP1Template(''), DEFAULT_P1_TEMPLATE);
});
