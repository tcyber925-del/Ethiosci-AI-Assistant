import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, cpSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { loadConfig, resolveVideoDir, ConfigError } from '../scripts/lib/config.mjs';
import { renderVideo } from '../scripts/render.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const FIXTURES = join(ROOT, 'tests', 'fixtures');

function tempRoot() {
  return mkdtempSync(join(tmpdir(), 'motion-resolve-'));
}

test('resolveVideoDir prefers the nested videos/<name> layout for bare names', () => {
  const root = tempRoot();
  try {
    cpSync(join(FIXTURES, 'tiny'), join(root, 'videos', 'tiny'), { recursive: true });
    assert.equal(resolveVideoDir(root, 'tiny'), join(root, 'videos', 'tiny'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('resolveVideoDir keeps the direct layout winning when both could match', () => {
  const root = tempRoot();
  try {
    cpSync(join(FIXTURES, 'tiny'), join(root, 'other'), { recursive: true });
    assert.equal(resolveVideoDir(root, 'other'), join(root, 'other'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('resolveVideoDir returns the direct path for missing names so loadConfig stays actionable', () => {
  const root = tempRoot();
  try {
    const resolved = resolveVideoDir(root, 'nope');
    assert.equal(resolved, join(root, 'nope'));
    assert.ok(!existsSync(join(resolved, 'video.json')));
    assert.throws(() => loadConfig(resolved), ConfigError);
    assert.throws(() => loadConfig(resolved), /missing/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('renderVideo resolves a bare name against the nested videos/<name> layout', async () => {
  const root = tempRoot();
  try {
    cpSync(join(FIXTURES, 'tiny'), join(root, 'videos', 'tiny'), { recursive: true });
    const result = await renderVideo('tiny', { rootDir: root, only: [0] });
    assert.equal(result.pngs.length, 1);
    const png = join(root, 'videos', 'tiny', 'out', 'frames', 'frame-00000.png');
    assert.ok(existsSync(png), `missing ${png}`);
    assert.ok(!existsSync(join(root, 'tiny')), 'must not fall back to <root>/<name>');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
