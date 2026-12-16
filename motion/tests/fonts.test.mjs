import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const FONTS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'templates', 'base', 'fonts');

const REQUIRED = [
  'inter-latin-400-normal.woff2',
  'inter-latin-700-normal.woff2',
  'anton-latin-400-normal.woff2',
  'spectral-latin-400-normal.woff2',
  'jetbrains-mono-latin-400-normal.woff2',
  'noto-sans-ethiopic-ethiopic-400-normal.woff2',
];

test('every template font file exists with woff2 magic bytes', () => {
  for (const name of REQUIRED) {
    const path = join(FONTS_DIR, name);
    assert.ok(existsSync(path), `missing ${path} — run: npm run fonts`);
    assert.ok(statSync(path).size > 1000, `${name} suspiciously small`);
    const magic = readFileSync(path).subarray(0, 4).toString('latin1');
    assert.equal(magic, 'wOF2', `${name} is not a woff2 file`);
  }
});
