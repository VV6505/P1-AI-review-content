import test from 'node:test';
import assert from 'node:assert/strict';
import { contrastOn, resolvePreviewScenePlans, resolvePreviewSurface } from '../src/features/p1-local/manual/preview-layout.ts';

const scene = (overrides = {}) => ({ id: '1', headline: '', badge: '', highlights: [], subtitle: '', assetId: 'asset', motion: 'none', ...overrides });

test('manual preview plans preserve explicit layouts and choose a closing scene', () => {
  const plans = resolvePreviewScenePlans([
    scene(),
    scene({ id: '2', layout: 'split-checklist' }),
    scene({ id: '3' }),
  ]);
  assert.deepEqual(plans.map(plan => plan.layout), ['hero-hook', 'split-checklist', 'cta-closer']);
  assert.equal(plans[2].surface, 'inverted');
});

test('manual preview derives a statistic and keeps readable text contrast', () => {
  const plans = resolvePreviewScenePlans([scene(), scene({ subtitle: 'Hơn 50 triệu người dùng' }), scene()]);
  assert.equal(plans[1].layout, 'stat-callout');
  assert.equal(plans[1].statValue, '50 M');
  assert.equal(contrastOn('#FFFFFF'), '#111827');
  assert.equal(contrastOn('#000000'), '#FFFFFF');
  assert.deepEqual(resolvePreviewSurface('#000000', '#FF0000', '#FFFFFF', 'base'), { bg: '#000000', accent: '#FF0000', card: '#FFFFFF' });
});
