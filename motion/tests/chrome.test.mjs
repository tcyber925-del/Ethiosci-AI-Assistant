import { test } from 'node:test';
import assert from 'node:assert/strict';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { launchBrowser, openVideoPage } from '../scripts/lib/browser.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const TEMPLATE = join(ROOT, 'templates', 'base', 'index.html');

const cfg = {
  name: 'base', width: 1920, height: 1080, fps: 30, durationSec: 6,
  audio: null, audioPath: null, htmlPath: TEMPLATE,
  outDir: join(ROOT, 'templates', 'base', 'out'),
  outPath: join(ROOT, 'templates', 'base', 'out', 'base.mp4'),
};

test('openVideoPage hides preview chrome for every headless consumer', async (t) => {
  let browser;
  try {
    browser = await launchBrowser();
  } catch (err) {
    return t.skip(String(err));
  }
  try {
    const { page } = await openVideoPage(browser, cfg);
    const display = await page.evaluate(
      () => getComputedStyle(document.getElementById('controls')).display,
    );
    assert.equal(display, 'none', 'Play/Replay chrome must be hidden in headless pages');
    const hasCanvas = await page.evaluate(() => !!document.getElementById('c'));
    assert.ok(hasCanvas, 'canvas #c must remain present');
    await page.close();
  } finally {
    await browser.close();
  }
});
