import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const MOTION_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const pkg = JSON.parse(readFileSync(join(MOTION_ROOT, 'package.json'), 'utf8'));

test('package.json declares the ethiosci-motion project', () => {
  assert.equal(pkg.name, 'ethiosci-motion');
  assert.equal(pkg.private, true);
  assert.equal(pkg.type, 'module');
  assert.equal(pkg.engines.node, '>=24');
});

test('npm scripts point at the pipeline entrypoints', () => {
  assert.equal(pkg.scripts.render, 'node scripts/render.mjs');
  assert.equal(pkg.scripts.frame, 'node scripts/frame.mjs');
  assert.equal(pkg.scripts.fonts, 'node scripts/fonts.mjs');
  // Node 24's --test takes glob patterns, not directories (see plan deviation note).
  assert.equal(pkg.scripts.test, 'node --test "tests/**/*.test.mjs"');
});

test('playwright is pinned exactly and the fontsource deps are declared', () => {
  assert.equal(pkg.devDependencies.playwright, '1.61.1');
  for (const font of ['inter', 'anton', 'spectral', 'jetbrains-mono', 'noto-sans-ethiopic']) {
    assert.ok(
      pkg.devDependencies[`@fontsource/${font}`],
      `missing devDependency @fontsource/${font}`,
    );
  }
});

test('lockfile pins the installed playwright to the declared version', () => {
  const lock = JSON.parse(readFileSync(join(MOTION_ROOT, 'package-lock.json'), 'utf8'));
  assert.equal(lock.packages['node_modules/playwright'].version, pkg.devDependencies.playwright);
});

test('videos/.gitkeep exists and .gitignore excludes render artifacts', () => {
  assert.ok(existsSync(join(MOTION_ROOT, 'videos', '.gitkeep')), 'missing motion/videos/.gitkeep');

  const gitignore = readFileSync(join(MOTION_ROOT, '..', '.gitignore'), 'utf8');
  assert.match(gitignore, /^motion\/videos\/\*\/out\/$/m, '.gitignore missing motion/videos/*/out/');
  assert.match(gitignore, /^motion\/videos\/\*\/frames\/$/m, '.gitignore missing motion/videos/*/frames/');
});
