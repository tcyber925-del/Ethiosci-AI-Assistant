import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const MOTION_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const brand = readFileSync(join(MOTION_ROOT, 'brand.md'), 'utf8');
const motion = readFileSync(join(MOTION_ROOT, 'MOTION.md'), 'utf8');

test('brand.md carries the canonical facts', () => {
  const facts = [
    'EthioSci',
    'Grades 7\u201312',
    'biology', 'chemistry', 'physics', 'mathematics',
    'Amharic', 'English',
    '@ethiobio_bot',
    'ethiosci.app',
    '#14B8A6', '#FAFAFA',
    'Noto Sans Ethiopic',
    'citations',
    'Free for learners',
  ];
  for (const fact of facts) {
    assert.ok(brand.includes(fact), `brand.md missing fact: ${fact}`);
  }
});

test('brand.md forbids inventing numbers', () => {
  assert.match(brand, /No invented numbers/);
});

test('MOTION.md defines palette, easings, banned defaults, and Ethiopic rule', () => {
  for (const needle of [
    '#0C0F0E', '#14B8A6', '#0D9488', '#FAFAFA',
    'easeOutExpo', 'easeInOutCubic',
    'Motion on twos',
    'Typewriter', 'Glow', 'Lorem ipsum',
    'Whole-word animation only',
    'Noto Sans Ethiopic',
    'seek(t)',
    'pure function of time',
  ]) {
    assert.ok(motion.includes(needle), `MOTION.md missing: ${needle}`);
  }
});
