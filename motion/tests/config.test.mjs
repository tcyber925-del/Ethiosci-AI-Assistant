import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import {
  DEFAULTS, ConfigError, loadConfig, frameCount, ffmpegArgs,
  assertConfigMatchesPage,
} from '../scripts/lib/config.mjs';

const FIXTURES = join(dirname(fileURLToPath(import.meta.url)), 'fixtures');

function tempVideo({ json, withHtml = true }) {
  const dir = mkdtempSync(join(tmpdir(), 'motion-cfg-'));
  writeFileSync(join(dir, 'video.json'), JSON.stringify(json));
  if (withHtml) writeFileSync(join(dir, 'index.html'), '<html></html>');
  return dir;
}

test('loadConfig applies defaults and resolves paths', () => {
  const dir = join(FIXTURES, 'tiny');
  const cfg = loadConfig(dir);
  assert.equal(cfg.width, 320);
  assert.equal(cfg.height, 180);
  assert.equal(cfg.fps, 30);
  assert.equal(cfg.durationSec, 0.5);
  assert.equal(cfg.name, 'tiny');
  assert.equal(cfg.htmlPath, join(dir, 'index.html'));
  assert.equal(cfg.outPath, join(dir, 'out', 'tiny.mp4'));
  assert.equal(cfg.audio, null);
});

test('loadConfig uses DEFAULTS for omitted width/height/fps', () => {
  const dir = tempVideo({ json: { durationSec: 2 } });
  try {
    const cfg = loadConfig(dir);
    assert.equal(cfg.width, DEFAULTS.width);
    assert.equal(cfg.height, DEFAULTS.height);
    assert.equal(cfg.fps, DEFAULTS.fps);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('loadConfig rejects invalid values with ConfigError', () => {
  const cases = [
    {},                                    // missing durationSec
    { durationSec: 0 },                    // zero duration
    { durationSec: -1 },                   // negative duration
    { durationSec: 1, width: 1921 },       // odd width (yuv420p)
    { durationSec: 1, height: 0 },         // invalid height
    { durationSec: 1, fps: 0 },            // invalid fps
    { durationSec: 1, audio: 'nope.wav' }, // missing audio file
  ];
  for (const json of cases) {
    const dir = tempVideo({ json });
    try {
      assert.throws(() => loadConfig(dir), ConfigError, JSON.stringify(json));
    } finally { rmSync(dir, { recursive: true, force: true }); }
  }
});

test('loadConfig rejects missing video.json and missing index.html', () => {
  const noJson = mkdtempSync(join(tmpdir(), 'motion-cfg-'));
  try {
    assert.throws(() => loadConfig(noJson), ConfigError);
  } finally { rmSync(noJson, { recursive: true, force: true }); }

  const noHtml = tempVideo({ json: { durationSec: 1 }, withHtml: false });
  try {
    assert.throws(() => loadConfig(noHtml), ConfigError);
  } finally { rmSync(noHtml, { recursive: true, force: true }); }
});

test('frameCount rounds to whole frames', () => {
  assert.equal(frameCount({ fps: 30, durationSec: 0.5 }), 15);
  assert.equal(frameCount({ fps: 30, durationSec: 15 }), 450);
});

test('ffmpegArgs builds image2pipe h264 yuv420p command', () => {
  const cfg = loadConfig(join(FIXTURES, 'tiny'));
  const args = ffmpegArgs(cfg);
  assert.ok(args.includes('image2pipe'));
  assert.ok(args.includes('libx264'));
  assert.ok(args.includes('yuv420p'));
  assert.ok(args.includes('18')); // crf
  assert.equal(args.at(-1), cfg.outPath);
  // exactly one input: the video pipe ('-i -'); no audio input configured
  assert.equal(args.filter((a) => a === '-i').length, 1);
});

test('ffmpegArgs adds audio input and aac when audio configured', () => {
  const dir = tempVideo({ json: { durationSec: 1, audio: 'bed.wav' } });
  mkdirSync(join(dir, 'out'), { recursive: true });
  writeFileSync(join(dir, 'bed.wav'), 'x');
  try {
    const cfg = loadConfig(dir);
    const args = ffmpegArgs(cfg);
    const iIdx = args.lastIndexOf('-i'); // first '-i' is the video pipe input
    assert.ok(iIdx > 0);
    assert.equal(args[iIdx + 1], cfg.audioPath);
    assert.ok(args.includes('aac'));
    assert.ok(args.includes('-shortest'));
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('assertConfigMatchesPage throws on mismatch, passes on equal', () => {
  const cfg = loadConfig(join(FIXTURES, 'tiny'));
  assert.doesNotThrow(() => assertConfigMatchesPage(cfg, 0.5));
  assert.throws(() => assertConfigMatchesPage(cfg, 9), ConfigError);
  assert.throws(() => assertConfigMatchesPage(cfg, 0.6), ConfigError); // beyond 1-frame tolerance
  assert.doesNotThrow(() => assertConfigMatchesPage(cfg, 0.5001)); // within 1-frame tolerance
});
