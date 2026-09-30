import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, mkdtempSync, cpSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { captureFrame } from '../scripts/frame.mjs';

const FIXTURES = join(dirname(fileURLToPath(import.meta.url)), 'fixtures');

function withFixture(name) {
  const dir = mkdtempSync(join(tmpdir(), 'motion-frame-'));
  cpSync(join(FIXTURES, name), join(dir, name), { recursive: true });
  return dir;
}

function withTiny() {
  return withFixture('tiny');
}

test('captureFrame writes a valid PNG at a fractional time', async () => {
  const dir = withTiny();
  try {
    const path = await captureFrame('tiny', 0.25, { rootDir: dir });
    assert.ok(existsSync(path), `missing ${path}`);
    assert.match(path, /frame-at-0\.25s\.png$/);
    const magic = readFileSync(path).subarray(0, 4).toString('latin1');
    assert.equal(magic, '\x89PNG');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('captureFrame rejects times beyond the video duration', async () => {
  const dir = withTiny();
  try {
    await assert.rejects(() => captureFrame('tiny', 99, { rootDir: dir }), /beyond duration/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('captureFrame rejects negative or non-numeric times', async () => {
  const dir = withTiny();
  try {
    await assert.rejects(() => captureFrame('tiny', -1, { rootDir: dir }), /non-negative/);
    await assert.rejects(() => captureFrame('tiny', NaN, { rootDir: dir }), /non-negative/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('captureFrame rejects on config/page duration mismatch', async () => {
  // fixtures/mismatch: video.json durationSec 0.5 vs page window.DURATION 9.
  const dir = withFixture('mismatch');
  try {
    await assert.rejects(
      () => captureFrame('mismatch', 0.1, { rootDir: dir }),
      /duration mismatch/,
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
