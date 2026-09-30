import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import {
  existsSync, mkdtempSync, cpSync, rmSync, readFileSync,
  mkdirSync, writeFileSync, chmodSync,
} from 'node:fs';
import { join, dirname } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { renderVideo } from '../scripts/render.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const FIXTURES = join(ROOT, 'tests', 'fixtures');

function ffprobe(file, entry) {
  return execFileSync(
    'ffprobe',
    ['-v', 'error', '-show_entries', entry, '-of', 'csv=p=0', file],
    { encoding: 'utf8' },
  ).trim();
}

function withFixture(name) {
  const dir = mkdtempSync(join(tmpdir(), 'motion-render-'));
  cpSync(join(FIXTURES, name), join(dir, name), { recursive: true });
  return dir;
}

/** Copy the tiny fixture as production `tiny`, with video.json overrides. */
function tempVideo({ json = {} } = {}) {
  const dir = withFixture('tiny');
  const videoJson = join(dir, 'tiny', 'video.json');
  const merged = { ...JSON.parse(readFileSync(videoJson, 'utf8')), ...json };
  writeFileSync(videoJson, JSON.stringify(merged));
  // Keep window.DURATION in sync so the determinism gate passes and the
  // test reaches the ffmpeg spawn (otherwise it rejects with duration mismatch).
  const htmlPath = join(dir, 'tiny', 'index.html');
  const html = readFileSync(htmlPath, 'utf8').replace(
    /window\.DURATION = [^;]+;/,
    `window.DURATION = ${merged.durationSec};`,
  );
  writeFileSync(htmlPath, html);
  return dir;
}

test('renderVideo encodes a playable h264 mp4 from the tiny fixture', async () => {
  const dir = withFixture('tiny');
  try {
    const result = await renderVideo('tiny', { rootDir: dir });
    assert.equal(result.frames, 15); // 0.5s @ 30fps
    assert.ok(existsSync(result.outPath), 'mp4 not written');

    const duration = parseFloat(ffprobe(result.outPath, 'format=duration'));
    assert.ok(Math.abs(duration - 0.5) < 0.15, `duration ${duration}s, expected ~0.5s`);
    assert.equal(ffprobe(result.outPath, 'stream=codec_name'), 'h264');
    assert.equal(ffprobe(result.outPath, 'stream=pix_fmt'), 'yuv420p');
    assert.equal(ffprobe(result.outPath, 'stream=width'), '320');
    assert.equal(ffprobe(result.outPath, 'stream=height'), '180');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('renderVideo refuses duration mismatch instead of shipping wrong length', async () => {
  const dir = withFixture('mismatch');
  try {
    await assert.rejects(() => renderVideo('mismatch', { rootDir: dir }), /duration mismatch/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('renderVideo --preview seeks all frames without encoding', async () => {
  const dir = withFixture('tiny');
  try {
    const result = await renderVideo('tiny', { rootDir: dir, preview: true });
    assert.equal(result.frames, 15);
    assert.equal(result.outPath, null);
    assert.ok(!existsSync(join(dir, 'tiny', 'out', 'tiny.mp4')), 'preview must not encode');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('--frames writes QA stills at the requested indices', async () => {
  const dir = withFixture('tiny');
  try {
    const result = await renderVideo('tiny', { rootDir: dir, only: [0, 7, 14] });
    assert.equal(result.pngs.length, 3);
    for (const png of result.pngs) {
      assert.ok(existsSync(png), `missing ${png}`);
      const magic = readFileSync(png).subarray(0, 4).toString('latin1');
      assert.equal(magic, '\x89PNG', `${png} is not a PNG`);
    }
    assert.ok(!existsSync(join(dir, 'tiny', 'out', 'tiny.mp4')), '--frames must not encode video');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('renderVideo rejects cleanly when ffmpeg is missing', async () => {
  const dir = tempVideo({ json: { durationSec: 0.5 } });
  const savedPath = process.env.PATH;
  process.env.PATH = '/nonexistent-bin'; // no ffmpeg on PATH
  try {
    await assert.rejects(
      () => renderVideo('tiny', { rootDir: dir }),
      /ffmpeg not found/,
    );
  } finally {
    process.env.PATH = savedPath;
    rmSync(dir, { recursive: true, force: true });
  }
});

test('renderVideo reports ffmpeg death mid-encode instead of hanging', async () => {
  const dir = tempVideo({ json: { durationSec: 2 } }); // 60 frames — enough to outlive the child
  const binDir = join(dir, 'fakebin');
  mkdirSync(binDir, { recursive: true });
  const fake = join(binDir, 'ffmpeg');
  writeFileSync(fake, '#!/bin/sh\necho "simulated failure" >&2\nexit 3\n');
  chmodSync(fake, 0o755);
  const savedPath = process.env.PATH;
  process.env.PATH = `${binDir}:${savedPath}`;
  try {
    await assert.rejects(
      () => renderVideo('tiny', { rootDir: dir }),
      /ffmpeg exited 3[\s\S]*simulated failure/,
    );
  } finally {
    process.env.PATH = savedPath;
    rmSync(dir, { recursive: true, force: true });
  }
});
