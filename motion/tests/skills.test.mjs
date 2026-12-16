import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const SKILLS = ['brand-intake', 'motion-brief-writer', 'launch-video', 'vox-explainer', 'motion-effects', 'reel-export'];

test('motion graphics skills are vendored into .agents/skills/', () => {
  for (const skill of SKILLS) {
    const path = join(REPO, '.agents', 'skills', skill, 'SKILL.md');
    assert.ok(existsSync(path), `missing ${path} — run: npx skills add charlie947/motion-graphics-skills`);
  }
});

test('skills-lock.json tracks the motion-graphics package', () => {
  const lock = JSON.parse(readFileSync(join(REPO, 'skills-lock.json'), 'utf8'));
  const sources = Object.values(lock.skills).map((s) => s.source);
  assert.ok(
    sources.some((src) => src.includes('motion-graphics-skills')),
    `skills-lock.json has no motion-graphics-skills entry; sources: ${sources.join(', ')}`,
  );
});
