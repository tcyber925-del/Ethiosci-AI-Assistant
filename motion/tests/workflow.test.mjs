import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = join(dirname(fileURLToPath(import.meta.url)), '..', '..');

test('workflow docs exist and are linked from AGENTS.md', () => {
  assert.ok(existsSync(join(REPO, 'motion', 'WORKFLOW.md')), 'missing motion/WORKFLOW.md');
  assert.ok(existsSync(join(REPO, '.opencode', 'rules', 'motion.md')), 'missing .opencode/rules/motion.md');
  const agents = readFileSync(join(REPO, 'AGENTS.md'), 'utf8');
  assert.ok(agents.includes('motion/WORKFLOW.md'), 'AGENTS.md Module Index missing motion row');
  const rules = readFileSync(join(REPO, '.opencode', 'rules', 'motion.md'), 'utf8');
  assert.ok(rules.includes('motion/WORKFLOW.md'), 'rules file must point at WORKFLOW.md');
});

test('WORKFLOW.md documents the real commands', () => {
  const wf = readFileSync(join(REPO, 'motion', 'WORKFLOW.md'), 'utf8');
  for (const cmd of [
    'node scripts/render.mjs',
    'node scripts/frame.mjs',
    'npm run fonts',
    'npm test',
    'npm run check:brand',
    'npx skills add charlie947/motion-graphics-skills',
  ]) {
    assert.ok(wf.includes(cmd), `WORKFLOW.md missing command: ${cmd}`);
  }
  for (const section of ['Brief', 'Build', 'Preview', 'QA', 'Render', 'brand.md', 'MOTION.md']) {
    assert.ok(wf.includes(section), `WORKFLOW.md missing step/section: ${section}`);
  }
  // Round-2 workflow-gap needles: frame paths, twos-quantization, determinism spec.
  for (const needle of ['out/frames', 'onTwos', 'determinism']) {
    assert.ok(wf.includes(needle), `WORKFLOW.md missing workflow-gap needle: ${needle}`);
  }
});
