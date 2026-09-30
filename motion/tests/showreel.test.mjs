import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadConfig } from '../scripts/lib/config.mjs';
import { launchBrowser, openVideoPage, seekTo, screenshotPNG } from '../scripts/lib/browser.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const PROD = join(ROOT, 'videos', 'showreel-15s');

// The brief's \u-escape spelling of AMHARIC was garbled (it decodes to a
// different string than the comment); use the literal Ethiopic characters so
// html.includes() matches the real on-screen copy — see task-10 report.
const AMHARIC = 'በአማርኛ እና በእንግሊዝኛ'; // በአማርኛ እና በእንግሊዝኛ

test('showreel config: 1920x1080 @ 30fps, 15s', () => {
  const cfg = loadConfig(PROD);
  assert.equal(cfg.width, 1920);
  assert.equal(cfg.height, 1080);
  assert.equal(cfg.fps, 30);
  assert.equal(cfg.durationSec, 15);
});

test('showreel ships a music bed: audio field declared, asset on disk', () => {
  const cfg = loadConfig(PROD);
  assert.equal(cfg.audio, 'music.mp3', 'video.json must declare the music bed');
  assert.ok(cfg.audioPath, 'audio path must resolve from video.json');
  assert.ok(existsSync(cfg.audioPath), `music bed missing on disk: ${cfg.audioPath}`);
});

test('showreel uses only brand.md copy — required present, banned absent', () => {
  const html = readFileSync(join(PROD, 'index.html'), 'utf8');
  const required = [
    'ETHIOSCI', 'BIOLOGY', 'CHEMISTRY', 'PHYSICS', 'MATHEMATICS',
    'GRADES 7\u201312', AMHARIC,
    'Textbook answers with citations', 'Adaptive quizzes', 'Lesson-plan copilot',
    'Free for learners', 'ethiosci.app', '@ethiobio_bot',
  ];
  for (const s of required) {
    assert.ok(html.includes(s), `showreel missing copy: ${s}`);
  }
  const banned = ['revolutionary', 'world-class', 'lorem', 'act now'];
  for (const b of banned) {
    assert.ok(!html.toLowerCase().includes(b.toLowerCase()), `banned copy present: ${b}`);
  }
});

test('showreel: duration, fonts (no tofu), and deterministic seek', async (t) => {
  let browser;
  try {
    browser = await launchBrowser();
  } catch (err) {
    return t.skip(String(err));
  }
  try {
    const cfg = loadConfig(PROD);
    const { page, duration } = await openVideoPage(browser, cfg);
    assert.equal(duration, 15, 'window.DURATION must be 15');

    const fontsOk = await page.evaluate(async () => {
      await document.fonts.load('64px "Noto Sans Ethiopic"', 'በአማርኛ');
      await document.fonts.load('64px Anton', 'ETHIOSCI');
      return {
        ethiopic: document.fonts.check('64px "Noto Sans Ethiopic"', 'በአማርኛ'),
        anton: document.fonts.check('64px Anton', 'ETHIOSCI'),
      };
    });
    assert.ok(fontsOk.ethiopic, 'Noto Sans Ethiopic failed to load — Amharic would be tofu');
    assert.ok(fontsOk.anton, 'Anton failed to load');

    // determinism across the showreel (mid-scene3 -> mid-scene5 -> back)
    await seekTo(page, 6.75);
    const a = await screenshotPNG(page);
    await seekTo(page, 12.9);
    await seekTo(page, 6.75);
    const b = await screenshotPNG(page);
    assert.ok(a.equals(b), 'showreel seek(6.75) differs after seeking elsewhere');

    await page.close();
  } finally {
    await browser.close();
  }
});
