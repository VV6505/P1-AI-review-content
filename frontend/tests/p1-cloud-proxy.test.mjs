import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import Module from 'node:module';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const filename = fileURLToPath(new URL('../src/app/api/p1/[...path]/route.ts', import.meta.url));
const compiled = ts.transpileModule(readFileSync(filename, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const routeModule = new Module(filename);
routeModule._compile(compiled, filename);
const { GET, POST } = routeModule.exports;
const context = path => ({ params: Promise.resolve({ path: path.split('/') }) });

test('cloud proxy forwards only the user credential and rejects unauthenticated writes', async () => {
  const oldFetch = globalThis.fetch;
  process.env.P1_LOCAL_MODE = '0';
  process.env.P1_CLOUD_MODE = '1';
  process.env.P1_API_BASE_URL = 'https://worker.example.com';
  process.env.P1_SERVICE_TOKEN = 'private-service-token';
  let sent;
  globalThis.fetch = async (url, options) => { sent = { url, options }; return Response.json({ ok: true }); };
  try {
    const path = 'products/00000000-0000-4000-8000-000000000001/videos';
    const denied = await POST(new Request(`https://app.example.com/api/p1/${path}`, { method: 'POST' }), context(path));
    assert.equal(denied.status, 401);
    assert.equal(sent, undefined);
    const response = await POST(new Request(`https://app.example.com/api/p1/${path}`, { method: 'POST', headers: { authorization: 'Bearer user-token' }, body: '{}' }), context(path));
    assert.equal(response.status, 200);
    assert.equal(sent.options.headers.get('authorization'), 'Bearer user-token');
    assert.equal(sent.options.headers.get('x-service-token'), null);
    const media = await GET(new Request('https://app.example.com/api/p1/jobs/00000000-0000-4000-8000-000000000001/video?access_token=secret'), context('jobs/00000000-0000-4000-8000-000000000001/video'));
    assert.equal(media.status, 400);
    const missing = await GET(new Request('https://app.example.com/api/p1/products'), context('products'));
    assert.equal(missing.status, 401);
    const demo = await GET(new Request('https://app.example.com/api/p1/products', { headers: { authorization: 'Bearer local-demo' } }), context('products'));
    assert.equal(demo.status, 401);
    globalThis.fetch = async () => Response.json({ templates: [{ id: 'review-pro' }] }, {
      headers: { 'content-encoding': 'br', 'content-length': '12' },
    });
    const catalog = await GET(new Request('https://app.example.com/api/p1/templates'), context('templates'));
    assert.equal(catalog.status, 200);
    assert.equal(catalog.headers.get('content-length'), null);
    assert.equal((await catalog.json()).templates[0].id, 'review-pro');
    process.env.P1_API_BASE_URL = 'http://worker.example.com';
    const insecure = await GET(new Request('https://app.example.com/api/p1/templates'), context('templates'));
    assert.equal(insecure.status, 503);
    process.env.P1_API_BASE_URL = 'https://worker.example.com';
    process.env.P1_LOCAL_MODE = '1';
    const conflictingModes = await GET(new Request('https://app.example.com/api/p1/templates'), context('templates'));
    assert.equal(conflictingModes.status, 503);
  } finally {
    globalThis.fetch = oldFetch;
    delete process.env.P1_CLOUD_MODE;
    delete process.env.P1_LOCAL_MODE;
    delete process.env.P1_API_BASE_URL;
    delete process.env.P1_SERVICE_TOKEN;
  }
});
