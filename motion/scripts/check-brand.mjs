#!/usr/bin/env node
/**
 * Structural check that brand.md / MOTION.md keep the sections skills rely on.
 * Does NOT re-verify facts against the dashboard (human review owns that).
 */
import { readFileSync, existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const REQUIRED = {
  'brand.md': ['#14B8A6', '#FAFAFA', 'EthioSci', 'Noto Sans Ethiopic', '@ethiobio_bot', 'No invented numbers'],
  'MOTION.md': ['#0C0F0E', 'easeOutExpo', 'easeInOutCubic', 'Motion on twos', 'Typewriter', 'Whole-word animation only', 'seek(t)'],
};

let failed = false;
for (const [file, needles] of Object.entries(REQUIRED)) {
  const path = join(ROOT, file);
  if (!existsSync(path)) {
    console.error(`check-brand: missing ${file}`);
    failed = true;
    continue;
  }
  const text = readFileSync(path, 'utf8');
  for (const needle of needles) {
    if (!text.includes(needle)) {
      console.error(`check-brand: ${file} missing "${needle}"`);
      failed = true;
    }
  }
}
if (failed) process.exit(1);
console.log('check-brand: ok');
