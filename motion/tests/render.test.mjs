import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, cpSync, rmSync, readFileSync } from 'node:fs';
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
