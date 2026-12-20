import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import Module, { createRequire } from 'node:module';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import ts from 'typescript';
import { TEMPLATE_CATALOG, resolveP1Template } from '../src/features/p1-local/template-catalog.ts';
import { TEMPLATE_CAPABILITIES } from '../src/features/p1-local/modular-config.ts';
import { CREATIVE_TEMPLATES } from '../src/features/templates/catalog.ts';
import { getTemplatePreview, TEMPLATE_PREVIEW_CATALOG } from '../src/features/studio/template-previews.ts';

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
test('P1-specific Product Spotlight stays selectable', () => {
  assert.equal(resolveP1Template('product-spotlight'), 'product-spotlight');
  assert.ok(TEMPLATE_CATALOG.some(item => item.id === 'product-spotlight'));
});

test('all CodeCast templates are selectable and P1 extensions are present', () => {
  const sourceIds = TEMPLATE_PREVIEW_CATALOG.map(item => item.id);
  assert.equal(sourceIds.length, 18);
  assert.deepEqual(TEMPLATE_CATALOG.slice(0, sourceIds.length).map(item => item.id), sourceIds);
  assert.deepEqual(
    new Set(TEMPLATE_CATALOG.slice(sourceIds.length).map(item => item.id)),
    new Set(['product-spotlight', ...CREATIVE_TEMPLATES.map(item => item.id)]),
  );
  for (const id of sourceIds) {
    assert.equal(resolveP1Template(id), id);
    assert.ok(TEMPLATE_CAPABILITIES[id]?.durationOptions.length, id);
  }
});

test('landing and Studio preview videos and their posters are available', () => {
  for (const path of [
    ...TEMPLATE_PREVIEW_CATALOG.flatMap(item => [item.videoUrl, item.posterUrl]),
    '/media/hero-creative-water.mp4', '/media/hero-creative-water.jpg',
    '/media/reviewlab-creator-tour.mp4', '/media/reviewlab-creator-tour.jpg',
    '/video-template/reviewlab-showcase.mp4', '/video-template/reviewlab-showcase.jpg',
    '/images/landing-creators.jpg', '/images/landing-founders.jpg', '/images/studio-workspace-preview.png',
  ]) {
    const local = readFileSync(join(frontend, 'public', path));
    assert.ok(local.length > 0, path);
    if (hasReference) assert.deepEqual(local, readFileSync(join(codecast, 'public', path)), path);
  }
});

test('P1 creative templates have full-frame Studio previews in both aspect ratios', () => {
  for (const item of CREATIVE_TEMPLATES) {
    assert.equal(getTemplatePreview(item.id)?.previewOrientation, 'landscape');
    for (const ratio of item.ratios) {
      const preview = getTemplatePreview(item.id, ratio);
      assert.equal(preview.videoUrl, item.previews[ratio]);
      assert.equal(preview.previewOrientation, ratio === '9:16' ? 'portrait' : 'landscape');
      assert.ok(preview.fullFrame);
      const video = readFileSync(join(frontend, 'public', preview.videoUrl));
      const poster = readFileSync(join(frontend, 'public', preview.posterUrl));
      assert.equal(video.toString('ascii', 4, 8), 'ftyp', preview.videoUrl);
      assert.equal(poster.readUInt16BE(0), 0xffd8, preview.posterUrl);
    }
  }
});

test('the imported landscape and portrait render stages are in the worker', () => {
  const assets = fileURLToPath(new URL('../../backend/services/worker/src/worker/render/assets/', import.meta.url));
  const source = join(codecast, '../AI-review-BE/services/worker/src/worker/render/assets');
  for (const file of [
    'brand_ribbon_stage.html', 'explainer_host_stage.html', 'light_grunge_stage.html',
    'kinetic_stage.html', 'modular_saas_stage.html', 'music_mv_stage.html',
    'stomp_stage.html', 'swiss_stage.html',
  ]) {
    const stage = read(join(assets, file));
    assert.ok(stage.length > 0, file);
    if (hasReference) assert.equal(stage, read(join(source, file)), file);
  }
  assert.ok(read(join(assets, 'modular_shell.html')).length > 0);
});

test('manual stepper identifies the active step throughout the workflow', () => {
  const { ManualStepper } = compile(read(join(frontend, 'src/features/p1-local/manual/stepper.tsx')));
  for (const stage of ['intake', 'crawl', 'pkb', 'script', 'production', 'done']) {
    const markup = html(ManualStepper, { stage });
    assert.equal((markup.match(/aria-current="step"/g) ?? []).length, 1);
    assert.match(markup, /local-p1-stepper-nav/);
  }
});

test('automation previews and downloads videos for both aspect ratios', () => {
  const { AutomationVideoTile } = compile(read(join(frontend, 'src/features/p1-local/automation/video-tile.tsx')));
  for (const ratio of ['9:16', '16:9']) {
    const props = { item: { jobId: 'example', templateName: 'Review Pro', ratio, duration: '30' }, accessToken: null, onEdit() {} };
    const markup = html(AutomationVideoTile, props);
    assert.match(markup, new RegExp(ratio));
    assert.match(markup, /is-(vertical|landscape)/);
    assert.match(markup, /\/api\/p1\/jobs\/example\/video/);
  }
});

test('manual exports preserve the download and explain legacy Music fallback', () => {
  const { ManualVideoResult } = compile(read(join(frontend, 'src/features/p1-local/manual/video-result.tsx')));
  const props = {
    qa: { passed: true, warnings: [] },
    manifest: { template: 'review-pro', ratio: '9:16', duration_s: 30 },
    session: { videoJobId: 'example' },
    accessToken: null, stepHeadingRef: null, busy: false,
    retryProduction() {}, returnToScript() {}, restartDiscovery() {},
  };
  assert.match(html(ManualVideoResult, props), /\/api\/p1\/jobs\/example\/video/);
  const fallback = html(ManualVideoResult, { ...props, manifest: { ...props.manifest, template: 'music-mv', audio_source: 'local_fallback' } });
  assert.match(fallback, /chưa có bài hát AI/);
});
