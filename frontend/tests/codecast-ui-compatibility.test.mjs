import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import Module, { createRequire } from 'node:module';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import ts from 'typescript';
import { TEMPLATE_CATALOG, resolveP1Template } from '../src/features/p1-local/template-catalog.ts';
import { TEMPLATE_CAPABILITIES } from '../src/features/p1-local/modular-config.ts';
import { CREATIVE_TEMPLATES } from '../src/features/templates/catalog.ts';

const frontend = fileURLToPath(new URL('../', import.meta.url));
const codecast = fileURLToPath(new URL('../../../CodeCast-AI/AI-review-FE/', import.meta.url));
const hasReference = existsSync(join(codecast, 'src/features/p1-local/flow.tsx'));
const read = path => readFileSync(path, 'utf8').replaceAll('\r\n', '\n');
const fixtureMediaUrl = (path, token) => token ? `${path}?access_token=${encodeURIComponent(token)}` : path;

// Compile the actual TSX components in memory; do not duplicate their rendered HTML in fixtures.
function compile(source) {
  const filename = join(frontend, 'tests', '__ui_comparison__.cjs');
  const compiledModule = new Module(filename);
  compiledModule.filename = filename;
  compiledModule.paths = Module._nodeModulePaths(dirname(filename));
  const require = createRequire(filename);
  compiledModule.require = id => id === '../auth' ? { p1MediaUrl: fixtureMediaUrl } : id === '../templates/catalog.ts' ? { CREATIVE_TEMPLATES } : require(id);
  const output = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
  }}).outputText;
  compiledModule._compile(output, filename);
  return compiledModule.exports;
}

const html = (Component, props) => renderToStaticMarkup(React.createElement(Component, props));
const helpers = `
  const p1MediaUrl = ${fixtureMediaUrl.toString()};
  function text(value, fallback = '') { return typeof value === 'string' ? value : fallback; }
  function list(value) { return Array.isArray(value) ? value : []; }
`;

test('P1-specific Product Spotlight stays selectable', () => {
  assert.equal(resolveP1Template('product-spotlight'), 'product-spotlight');
  assert.ok(TEMPLATE_CATALOG.some(item => item.id === 'product-spotlight'));
});

test('common template metadata and order follow CodeCast without removing P1 extensions', { skip: !hasReference }, () => {
  const source = read(join(codecast, 'src/features/p1-local/flow.tsx'));
  const catalog = source.match(/const TEMPLATE_CATALOG = \[[\s\S]*?\] as const;/)[0];
  const reference = compile(`const CREATIVE_TEMPLATES = ${JSON.stringify(CREATIVE_TEMPLATES)}; export ${catalog}`).TEMPLATE_CATALOG;
  assert.deepEqual(TEMPLATE_CATALOG.filter(item => item.id !== 'product-spotlight'), reference);
  assert.ok(TEMPLATE_CATALOG.length > reference.length);
});

test('all shared stylesheets match CodeCast', { skip: !hasReference }, () => {
  function walk(path) { return readdirSync(path, { withFileTypes: true }).flatMap(entry => {
    const full = join(path, entry.name);
    return entry.isDirectory() ? walk(full) : full.endsWith('.css') ? [full] : [];
  }); }
  const prefix = join(codecast, 'src');
  for (const path of walk(prefix)) {
    assert.equal(read(join(frontend, 'src', path.slice(prefix.length + 1))), read(path), path);
  }
});

test('CodeCast public demo media are present unchanged in P1', { skip: !hasReference }, () => {
  const sourceRoot = join(codecast, 'public');
  function visit(directory) {
    for (const entry of readdirSync(directory, { withFileTypes: true })) {
      const full = join(directory, entry.name);
      if (entry.isDirectory()) visit(full);
      else if (/\.(mp4|webm|wav|png|jpg|gif|svg|woff2)$/.test(entry.name)) {
        assert.deepEqual(readFileSync(join(frontend, 'public', full.slice(sourceRoot.length + 1))), readFileSync(full), full);
      }
    }
  }
  visit(sourceRoot);
});

test('shared template controls and render stages match CodeCast', { skip: !hasReference }, () => {
  const reference = compile(read(join(codecast, 'src/features/p1-local/modular-config.ts')));
  for (const [id, controls] of Object.entries(reference.TEMPLATE_CAPABILITIES)) {
    assert.deepEqual(TEMPLATE_CAPABILITIES[id], controls, id);
  }
  assert.ok(TEMPLATE_CAPABILITIES['product-spotlight']);
  const renderAssets = fileURLToPath(new URL('../../backend/services/worker/src/worker/render/assets/', import.meta.url));
  const sourceAssets = join(codecast, '../AI-review-BE/services/worker/src/worker/render/assets');
  for (const file of readdirSync(sourceAssets).filter(name => name.endsWith('.html'))) {
    assert.equal(read(join(renderAssets, file)), read(join(sourceAssets, file)), file);
  }
});

test('Manual stepper renders the same markup as CodeCast at every step', { skip: !hasReference }, () => {
  const source = read(join(codecast, 'src/features/p1-local/flow.tsx'));
  const stages = source.match(/const stages: Array<\[Stage, string\]> = \[[\s\S]*?\];/)[0];
  const navStart = source.indexOf('<nav className="local-p1-stepper-nav"');
  const nav = source.slice(navStart, source.indexOf('</nav>', navStart) + 6);
  const Expected = compile(`import { Check } from 'lucide-react'; ${stages}
    export function Expected({stage}) { const stageIndex = stages.findIndex(([key]) => key === stage); return (${nav}); }
  `).Expected;
  const { ManualStepper } = compile(read(join(frontend, 'src/features/p1-local/manual/stepper.tsx')));
  for (const stage of ['intake', 'crawl', 'pkb', 'script', 'production', 'done']) {
    assert.equal(html(ManualStepper, { stage }), html(Expected, { stage }));
  }
});

test('Automation result tile matches CodeCast for portrait and landscape', { skip: !hasReference }, () => {
  const source = read(join(codecast, 'src/features/p1-local/flow.tsx'));
  const start = source.indexOf('galleryVideos.map(item => {') + 'galleryVideos.map(item => {'.length;
  const body = source.slice(start, source.indexOf('\n              })}', start));
  const Expected = compile(`import { Download, SlidersHorizontal } from 'lucide-react'; ${helpers}
    export function Expected({item, accessToken, onEdit: openManualStudio}) { ${body} }
  `).Expected;
  const { AutomationVideoTile } = compile(read(join(frontend, 'src/features/p1-local/automation/video-tile.tsx')));
  for (const ratio of ['9:16', '16:9']) {
    const props = { item: { jobId: 'example', templateName: 'Review Pro', ratio, duration: '30' }, accessToken: null, onEdit() {} };
    assert.equal(html(AutomationVideoTile, props), html(Expected, props));
  }
});

test('normal Manual download result matches CodeCast while P1 retains Music fallback warnings', { skip: !hasReference }, () => {
  const source = read(join(codecast, 'src/features/p1-local/flow.tsx'));
  const start = source.indexOf('<section', source.indexOf('!autoRunning && stage === "done" && videoJob && <section'));
  const section = source.slice(start, source.indexOf('</section>}', start) + '</section>'.length);
  const Expected = compile(`${helpers} export function Expected(props) {
    const {qa, manifest, session, accessToken, busy, stepHeadingRef, retryProduction, returnToScript, restartDiscovery} = props;
    return (${section}); }
  `).Expected;
  const { ManualVideoResult } = compile(read(join(frontend, 'src/features/p1-local/manual/video-result.tsx')));
  const props = { qa: {passed: true, warnings: []}, manifest: {template: 'review-pro', ratio: '9:16', duration_s: 30}, session: {videoJobId: 'example'}, accessToken: null, stepHeadingRef: null, busy: false, retryProduction() {}, returnToScript() {}, restartDiscovery() {} };
  assert.equal(html(ManualVideoResult, props), html(Expected, props));
  const fallback = html(ManualVideoResult, {...props, manifest: {...props.manifest, template: 'music-mv', audio_source: 'local_fallback'}});
  assert.ok(fallback.includes('chưa có bài hát AI'));
});
