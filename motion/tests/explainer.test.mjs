import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadConfig } from '../scripts/lib/config.mjs';
import { launchBrowser, openVideoPage, seekTo, screenshotPNG } from '../scripts/lib/browser.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const PROD = join(ROOT, 'videos', 'explainer-adaptive-quizzes');

test('explainer config: 1920x1080 @ 30fps, 10s', () => {
  const cfg = loadConfig(PROD);
  assert.equal(cfg.width, 1920);
  assert.equal(cfg.height, 1080);
  assert.equal(cfg.fps, 30);
  assert.equal(cfg.durationSec, 10);
});

test('explainer uses only brand.md copy — required present, banned absent', () => {
  const html = readFileSync(join(PROD, 'index.html'), 'utf8');
  const required = [
    'Adaptive quizzing',
    "difficulty adapts to the student's answers",
    'an explanation after every question',
    'Free for learners',
    'ethiosci.app',
  ];
  for (const s of required) assert.ok(html.includes(s), `explainer missing copy: ${s}`);
  const banned = ['revolutionary', 'world-class', 'lorem', 'act now', 'guaranteed'];
  for (const b of banned) {
    assert.ok(!html.toLowerCase().includes(b.toLowerCase()), `banned copy present: ${b}`);
  }
  // '#1' as a bare claim ("#1 in ...") — not when it starts a palette hex like #14B8A6.
  assert.ok(!/#1(?![0-9a-f])/i.test(html), "banned copy present: '#1'");
});

test('explainer: duration, fonts, and deterministic seek', async (t) => {
  let browser;
  try {
    browser = await launchBrowser();
  } catch (err) {
    return t.skip(String(err));
  }
  try {
    const cfg = loadConfig(PROD);
    const { page, duration } = await openVideoPage(browser, cfg);
    assert.equal(duration, 10, 'window.DURATION must be 10');

    // Fonts must actually load (no default-browser-font fallback in final frames).
    // This production uses no Ethiopic text, so assert the Latin faces it draws with.
    const fontsOk = await page.evaluate(async () => {
      await document.fonts.load('64px Anton', 'Adaptive quizzing');
      await document.fonts.load('700 48px Inter', "difficulty adapts to the student's answers");
      await document.fonts.load('400 48px Spectral', 'Free for learners');
      await document.fonts.load('400 48px "JetBrains Mono"', 'ethiosci.app');
      return {
        anton: document.fonts.check('64px Anton', 'Adaptive quizzing'),
        inter: document.fonts.check('700 48px Inter', 'difficulty'),
        spectral: document.fonts.check('400 48px Spectral', 'Free for learners'),
        mono: document.fonts.check('400 48px "JetBrains Mono"', 'ethiosci.app'),
      };
    });
    assert.ok(fontsOk.anton, 'Anton failed to load');
    assert.ok(fontsOk.inter, 'Inter failed to load');
    assert.ok(fontsOk.spectral, 'Spectral failed to load');
    assert.ok(fontsOk.mono, 'JetBrains Mono failed to load');

    // Byte-determinism round-trip: two seeks to the same t -> identical PNGs.
    await seekTo(page, 4.5);
    const a = await screenshotPNG(page);
    await seekTo(page, 9.2);
    await seekTo(page, 4.5);
    const b = await screenshotPNG(page);
    assert.ok(a.equals(b), 'explainer seek(4.5) differs after seeking elsewhere');
    await page.close();
  } finally {
    await browser.close();
  }
});
