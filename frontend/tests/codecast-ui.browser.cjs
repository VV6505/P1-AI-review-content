// Read-only browser comparison. Start P1 on 3000 and CodeCast on 3001 first.
const { chromium } = require('playwright');
const { mkdirSync, existsSync, readFileSync } = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');

(async () => {
  const workspace = path.resolve(__dirname, '../../..');
  const bundled = path.join(workspace, '.tools/playwright-browsers/chromium_headless_shell-1243/chrome-headless-shell-win64/chrome-headless-shell.exe');
  const output = path.join(workspace, '_verification/codecast-ui-20261202');
  mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ headless: true, ...(existsSync(bundled) ? { executablePath: bundled } : {}) });
  const results = [];
  try {
    for (const width of [1440, 390]) {
      const screens = [];
      for (const [name, base] of [['codecast', process.env.REFERENCE_URL || 'http://127.0.0.1:3001'], ['p1', process.env.TEST_BASE_URL || 'http://127.0.0.1:3000']]) {
        const page = await browser.newPage({ viewport: { width, height: 1000 }, colorScheme: 'light' });
        const errors = [];
        page.on('pageerror', error => errors.push(error.message));
        await page.goto(`${base}/login`, { waitUntil: 'networkidle' });
        await page.locator('.auth-card').waitFor();
        await page.evaluate(() => document.fonts.ready);
        const card = page.locator('.auth-card');
        const geometry = await card.evaluate(element => {
          const style = getComputedStyle(element);
          const rect = element.getBoundingClientRect();
          return { width: rect.width, height: rect.height, radius: style.borderRadius, background: style.backgroundColor };
        });
        const text = await card.innerText();
        await card.screenshot({ path: path.join(output, `${name}-login-${width}.png`), animations: 'disabled', caret: 'hide' });
        assert.deepEqual(errors, [], `${name} browser errors`);
        screens.push({ geometry, text });
        await page.close();
      }
      assert.deepEqual(screens[1], screens[0], `Login layout/text differ at ${width}px`);
      assert.ok(readFileSync(path.join(output, `p1-login-${width}.png`)).equals(
        readFileSync(path.join(output, `codecast-login-${width}.png`))),
      `Login screenshots differ at ${width}px; check fonts are loaded in both servers`);
      results.push({ width, loginLayoutAndText: 'match', loginScreenshot: 'identical' });
    }
    console.log(JSON.stringify({ results, screenshots: output }));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
