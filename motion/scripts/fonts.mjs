#!/usr/bin/env node
/**
 * Copy the fonts the motion templates reference out of node_modules/@fontsource
 * into templates/base/fonts/ so renders are offline-deterministic.
 * Idempotent: overwrites existing copies. Run after `npm install`.
 */
import { copyFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const MOTION_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const OUT_DIR = join(MOTION_ROOT, 'templates', 'base', 'fonts');

/** destination filename -> source path under node_modules */
const MANIFEST = {
  'inter-latin-400-normal.woff2': '@fontsource/inter/files/inter-latin-400-normal.woff2',
  'inter-latin-700-normal.woff2': '@fontsource/inter/files/inter-latin-700-normal.woff2',
  'anton-latin-400-normal.woff2': '@fontsource/anton/files/anton-latin-400-normal.woff2',
  'spectral-latin-400-normal.woff2': '@fontsource/spectral/files/spectral-latin-400-normal.woff2',
  'jetbrains-mono-latin-400-normal.woff2': '@fontsource/jetbrains-mono/files/jetbrains-mono-latin-400-normal.woff2',
  'noto-sans-ethiopic-ethiopic-400-normal.woff2': '@fontsource/noto-sans-ethiopic/files/noto-sans-ethiopic-ethiopic-400-normal.woff2',
};

mkdirSync(OUT_DIR, { recursive: true });
for (const [dest, srcRel] of Object.entries(MANIFEST)) {
  const src = join(MOTION_ROOT, 'node_modules', srcRel);
  try {
    copyFileSync(src, join(OUT_DIR, dest));
    console.log(`fonts: ${dest}`);
  } catch (err) {
    console.error(`fonts: FAILED ${srcRel} (${err.code}) — check the name against the files/ listing`);
    process.exitCode = 1;
  }
}
