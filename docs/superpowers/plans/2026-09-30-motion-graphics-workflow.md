# EthioSci Motion Graphics Production Workflow — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an in-repo pipeline where an agent authors deterministic `seek(t)` animation code, previews it, and renders brand-accurate MP4 videos, validated by a first 15-second EthioSci showreel.

**Architecture:** Approach A — self-contained HTML/Canvas videos driven by a pure `window.seek(t)` function, rendered by headless Chrome (via Playwright: system Google Chrome first, bundled Chromium fallback) capturing PNG frames piped into FFmpeg. Shared config/browser helpers in `motion/scripts/lib/`, brand docs as the single source of facts, motion-graphics skills vendored into `.agents/skills/`.

**Tech Stack:** Node 24 (built-in `node --test`), Playwright 1.61 (browsers already cached), FFmpeg 6.1 (system), Google Chrome (system), `@fontsource/*` for offline fonts, `npx skills` for skill vendoring.

**Spec:** `docs/superpowers/specs/2026-09-30-motion-graphics-workflow-design.md` (copied into the repo by Task 1 from `/home/tcyber/.opencode/plan/2026-09-30-motion-graphics-workflow-design.md`). The plan argues from the spec; executors read both.

## Global Constraints

- Every frame is a pure function of time: video code must never use `requestAnimationFrame`, `Date.now()`, or unseeded randomness inside `seek(t)` (rAF is allowed ONLY in the preview Play loop, which merely calls `seek`).
- All copy and numbers come verbatim from `motion/brand.md` — no invented stats, claims, or testimonials.
- Brand: product name `EthioSci`; legacy `ethiobio_*` identifiers appear only where factually required (`@ethiobio_bot`).
- Colors: paper `#FAFAFA`, teal accent `#14B8A6` (dark teal `#0D9488`), ink `#0C0F0E` (dark video canvas), focus `#0284C7`, error `#DC2626`.
- Amharic renders in Noto Sans Ethiopic and animates whole-word — never letter-split Ethiopic glyphs.
- Renders are offline: no CDN/font/network fetches at render time; fonts bundled locally.
- Output MP4: H.264, `yuv420p`, CRF 18, default 1920×1080 @ 30 fps; v1 is silent (the `audio` config field is parsed and muxed only if present).
- Rendered binaries never commit: `motion/videos/*/out/` and `motion/videos/*/frames/` gitignored; pre-commit `check-added-large-files` must stay green.
- No changes to `src/`, `dashboard/`, CI workflows, or deployment.
- All new files: no trailing whitespace, end with a newline (pre-commit hooks).

## Review Focus

1. **Headless Chrome fails to launch** (sandbox/container) — expected: launch retries with `--no-sandbox`, then falls back to Playwright's bundled Chromium, and only then fails with an aggregated actionable message. Test: Task 3 `launchBrowser` retry/fallback test + Task 5 integration render.
2. **`seek(t)` impure or stateful** — expected: same `t` yields byte-identical frames; seeking backwards matches a fresh seek. Test: Task 3 determinism/statelessness tests, repeated for the real showreel in Task 10.
3. **`video.json` duration ≠ page `window.DURATION`** — expected: render refuses to run instead of silently producing a wrong-length video. Test: Task 2 unit test of `assertConfigMatchesPage`, Task 5 integration rejection test.
4. **Missing fonts → tofu boxes**, especially Ethiopic — expected: font files present before first production; `document.fonts.check` passes for Noto Sans Ethiopic. Test: Task 4 file/magic check, Task 10 in-page font check.
5. **FFmpeg pipe corruption/backpressure** — expected: a truncated/corrupt mp4 cannot ship silently; render checks the FFmpeg exit code and acceptance runs `ffprobe`. Test: Task 5 integration ffprobe assertions (duration ±, codec, pix_fmt).

---

### Task 1: Scaffold `motion/` workspace

**Files:**
- Create: `motion/package.json`
- Create: `motion/videos/.gitkeep`
- Modify: `.gitignore` (append motion section)
- Create: `docs/superpowers/specs/2026-09-30-motion-graphics-workflow-design.md` (spec copy)

**Interfaces:**
- Produces: `motion/` npm project `ethiosci-motion` with scripts `render`, `frame`, `fonts`, `test`; devDeps `playwright@1.61.1` (exact pin) + `@fontsource/{inter,anton,spectral,jetbrains-mono,noto-sans-ethiopic}`.

- [ ] **Step 1: Create `motion/package.json`**

```json
{
  "name": "ethiosci-motion",
  "private": true,
  "type": "module",
  "engines": { "node": ">=24" },
  "scripts": {
    "render": "node scripts/render.mjs",
    "frame": "node scripts/frame.mjs",
    "fonts": "node scripts/fonts.mjs",
    "test": "node --test \"tests/**/*.test.mjs\""
  },
  "devDependencies": {
    "playwright": "1.61.1",
    "@fontsource/inter": "^5.1.0",
    "@fontsource/anton": "^5.1.0",
    "@fontsource/spectral": "^5.1.0",
    "@fontsource/jetbrains-mono": "^5.1.0",
    "@fontsource/noto-sans-ethiopic": "^5.1.0"
  }
}
```

Pin `playwright` exactly to `1.61.1` so it matches the cached `chromium-1234` browser build in `~/.cache/ms-playwright`.

- [ ] **Step 2: Install dependencies**

Run: `cd motion && npm install --no-audit --no-fund`
Expected: installs; browsers already cached so no download. If Playwright attempts a browser download and fails offline, re-run: `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm install`.

- [ ] **Step 3: Create empty `motion/videos/.gitkeep`**

- [ ] **Step 4: Append to `.gitignore`**

```
# Motion graphics renders (video outputs are build artifacts)
motion/videos/*/out/
motion/videos/*/frames/
```

- [ ] **Step 5: Copy the spec into the repo**

Run: `cp "/home/tcyber/.opencode/plan/2026-09-30-motion-graphics-workflow-design.md" docs/superpowers/specs/2026-09-30-motion-graphics-workflow-design.md`

- [ ] **Step 6: Verify the gitignore pattern**

Run: `mkdir -p motion/videos/_probe/out && touch motion/videos/_probe/out/x.mp4 && git check-ignore -v motion/videos/_probe/out/x.mp4; rm -rf motion/videos/_probe`
Expected: prints the `.gitignore` line matching `motion/videos/*/out/`, exit 0.

- [ ] **Step 7: Commit**

```bash
git add motion/package.json motion/package-lock.json motion/videos/.gitkeep .gitignore docs/superpowers/specs/2026-09-30-motion-graphics-workflow-design.md
git commit -m "feat(motion): scaffold motion graphics workspace"
```

---

### Task 2: Video config library (TDD)

**Files:**
- Create: `motion/scripts/lib/config.mjs`
- Create: `motion/tests/fixtures/tiny/video.json`
- Create: `motion/tests/fixtures/tiny/index.html`
- Test: `motion/tests/config.test.mjs`

**Interfaces:**
- Consumes: nothing.
- Produces (Tasks 5/6 depend on these exact names):
  - `DEFAULTS = { width: 1920, height: 1080, fps: 30 }`
  - `class ConfigError extends Error`
  - `loadConfig(videoDir: string) -> VideoConfig` — reads `videoDir/video.json`; `htmlPath` must exist; resolves `outDir`, `outPath`, `audioPath`.
  - `VideoConfig = { name, width, height, fps, durationSec, audio|null, audioPath|null, htmlPath, outDir, outPath }`
  - `frameCount(cfg) -> number` = `Math.round(fps * durationSec)`
  - `ffmpegArgs(cfg) -> string[]`
  - `assertConfigMatchesPage(cfg, pageDuration) -> void` (throws `ConfigError`)

- [ ] **Step 1: Create fixtures**

`motion/tests/fixtures/tiny/video.json`:

```json
{ "width": 320, "height": 180, "fps": 30, "durationSec": 0.5 }
```

`motion/tests/fixtures/tiny/index.html` (minimal seek page; rendered by Task 5):

```html
<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>tiny fixture</title>
<style>html,body{margin:0;background:#111}canvas{display:block}</style></head>
<body><canvas id="c" width="320" height="180"></canvas>
<script>
window.DURATION = 0.5;
const ctx = document.getElementById('c').getContext('2d');
window.seek = function seek(t) {
  ctx.fillStyle = '#111';
  ctx.fillRect(0, 0, 320, 180);
  ctx.fillStyle = '#14B8A6';
  ctx.fillRect(0, 0, Math.round((t / window.DURATION) * 320), 180);
};
window.seek(0);
</script>
</body>
</html>
```

- [ ] **Step 2: Write the failing tests**

`motion/tests/config.test.mjs`:

```js
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import {
  DEFAULTS, ConfigError, loadConfig, frameCount, ffmpegArgs,
  assertConfigMatchesPage,
} from '../scripts/lib/config.mjs';

const FIXTURES = join(dirname(fileURLToPath(import.meta.url)), 'fixtures');

function tempVideo({ json, withHtml = true }) {
  const dir = mkdtempSync(join(tmpdir(), 'motion-cfg-'));
  writeFileSync(join(dir, 'video.json'), JSON.stringify(json));
  if (withHtml) writeFileSync(join(dir, 'index.html'), '<html></html>');
  return dir;
}

test('loadConfig applies defaults and resolves paths', () => {
  const dir = join(FIXTURES, 'tiny');
  const cfg = loadConfig(dir);
  assert.equal(cfg.width, 320);
  assert.equal(cfg.height, 180);
  assert.equal(cfg.fps, 30);
  assert.equal(cfg.durationSec, 0.5);
  assert.equal(cfg.name, 'tiny');
  assert.equal(cfg.htmlPath, join(dir, 'index.html'));
  assert.equal(cfg.outPath, join(dir, 'out', 'tiny.mp4'));
  assert.equal(cfg.audio, null);
});

test('loadConfig uses DEFAULTS for omitted width/height/fps', () => {
  const dir = tempVideo({ json: { durationSec: 2 } });
  try {
    const cfg = loadConfig(dir);
    assert.equal(cfg.width, DEFAULTS.width);
    assert.equal(cfg.height, DEFAULTS.height);
    assert.equal(cfg.fps, DEFAULTS.fps);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('loadConfig rejects invalid values with ConfigError', () => {
  const cases = [
    {},                                    // missing durationSec
    { durationSec: 0 },                    // zero duration
    { durationSec: -1 },                   // negative duration
    { durationSec: 1, width: 1921 },       // odd width (yuv420p)
    { durationSec: 1, height: 0 },         // invalid height
    { durationSec: 1, fps: 0 },            // invalid fps
    { durationSec: 1, audio: 'nope.wav' }, // missing audio file
  ];
  for (const json of cases) {
    const dir = tempVideo({ json });
    try {
      assert.throws(() => loadConfig(dir), ConfigError, JSON.stringify(json));
    } finally { rmSync(dir, { recursive: true, force: true }); }
  }
});

test('loadConfig rejects missing video.json and missing index.html', () => {
  const noJson = mkdtempSync(join(tmpdir(), 'motion-cfg-'));
  try {
    assert.throws(() => loadConfig(noJson), ConfigError);
  } finally { rmSync(noJson, { recursive: true, force: true }); }

  const noHtml = tempVideo({ json: { durationSec: 1 }, withHtml: false });
  try {
    assert.throws(() => loadConfig(noHtml), ConfigError);
  } finally { rmSync(noHtml, { recursive: true, force: true }); }
});

test('frameCount rounds to whole frames', () => {
  assert.equal(frameCount({ fps: 30, durationSec: 0.5 }), 15);
  assert.equal(frameCount({ fps: 30, durationSec: 15 }), 450);
});

test('ffmpegArgs builds image2pipe h264 yuv420p command', () => {
  const cfg = loadConfig(join(FIXTURES, 'tiny'));
  const args = ffmpegArgs(cfg);
  assert.ok(args.includes('image2pipe'));
  assert.ok(args.includes('libx264'));
  assert.ok(args.includes('yuv420p'));
  assert.ok(args.includes('18')); // crf
  assert.equal(args.at(-1), cfg.outPath);
  assert.equal(args.filter((a) => a === '-i').length, 1); // exactly one input: video pipe, no audio
});

test('ffmpegArgs adds audio input and aac when audio configured', () => {
  const dir = tempVideo({ json: { durationSec: 1, audio: 'bed.wav' } });
  mkdirSync(join(dir, 'out'), { recursive: true });
  writeFileSync(join(dir, 'bed.wav'), 'x');
  try {
    const cfg = loadConfig(dir);
    const args = ffmpegArgs(cfg);
    const iIdx = args.lastIndexOf('-i'); // first '-i' is the video pipe input
    assert.ok(iIdx > 0);
    assert.equal(args[iIdx + 1], cfg.audioPath);
    assert.ok(args.includes('aac'));
    assert.ok(args.includes('-shortest'));
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('assertConfigMatchesPage throws on mismatch, passes on equal', () => {
  const cfg = loadConfig(join(FIXTURES, 'tiny'));
  assert.doesNotThrow(() => assertConfigMatchesPage(cfg, 0.5));
  assert.throws(() => assertConfigMatchesPage(cfg, 9), ConfigError);
  assert.throws(() => assertConfigMatchesPage(cfg, 0.6), ConfigError); // beyond 1-frame tolerance
  assert.doesNotThrow(() => assertConfigMatchesPage(cfg, 0.5001)); // within 1-frame tolerance
});
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd motion && npm test`
Expected: FAIL — cannot find `../scripts/lib/config.mjs`.

- [ ] **Step 4: Write minimal implementation**

`motion/scripts/lib/config.mjs`:

```js
import { readFileSync, existsSync } from 'node:fs';
import { basename, join, resolve } from 'node:path';

export const DEFAULTS = { width: 1920, height: 1080, fps: 30 };

export class ConfigError extends Error {
  constructor(message) {
    super(message);
    this.name = 'ConfigError';
  }
}

function fail(message) {
  throw new ConfigError(message);
}

/**
 * Read and validate a production's video.json.
 * durationSec is mandatory; width/height/fps default to DEFAULTS.
 * Width/height must be even (yuv420p requirement).
 */
export function loadConfig(videoDir) {
  const dir = resolve(videoDir);
  const jsonPath = join(dir, 'video.json');
  if (!existsSync(jsonPath)) fail(`missing ${jsonPath}`);

  let raw;
  try {
    raw = JSON.parse(readFileSync(jsonPath, 'utf8'));
  } catch (err) {
    fail(`invalid JSON in ${jsonPath}: ${err.message}`);
  }
  if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) {
    fail(`${jsonPath} must contain a JSON object`);
  }

  const width = raw.width ?? DEFAULTS.width;
  const height = raw.height ?? DEFAULTS.height;
  const fps = raw.fps ?? DEFAULTS.fps;
  const durationSec = raw.durationSec;

  if (typeof durationSec !== 'number' || !Number.isFinite(durationSec) || durationSec <= 0) {
    fail(`durationSec must be a positive number, got ${JSON.stringify(durationSec)}`);
  }
  for (const [key, value] of [['width', width], ['height', height]]) {
    if (!Number.isInteger(value) || value <= 0) fail(`${key} must be a positive integer, got ${value}`);
    if (value % 2 !== 0) fail(`${key} must be even for yuv420p, got ${value}`);
  }
  if (!Number.isInteger(fps) || fps <= 0) fail(`fps must be a positive integer, got ${fps}`);

  const htmlPath = join(dir, 'index.html');
  if (!existsSync(htmlPath)) fail(`missing ${htmlPath}`);

  let audio = null;
  let audioPath = null;
  if (raw.audio != null) {
    if (typeof raw.audio !== 'string') fail('audio must be a string path');
    audioPath = resolve(dir, raw.audio);
    if (!existsSync(audioPath)) fail(`audio file not found: ${audioPath}`);
    audio = raw.audio;
  }

  const name = basename(dir);
  const outDir = join(dir, 'out');
  return {
    name, width, height, fps, durationSec, audio, audioPath,
    htmlPath, outDir, outPath: join(outDir, `${name}.mp4`),
  };
}

/**
 * Resolve a production directory for a CLI `name` argument.
 * Prefers `<root>/<name>` (explicit paths, test fixtures), falls back to
 * `<root>/videos/<name>` (the production layout WORKFLOW.md and spec §12
 * document), then returns `<root>/<name>` so loadConfig's error stays actionable.
 */
export function resolveVideoDir(rootDir, name) {
  const direct = join(rootDir, name);
  if (existsSync(join(direct, 'video.json'))) return direct;
  const nested = join(rootDir, 'videos', name);
  if (existsSync(join(nested, 'video.json'))) return nested;
  return direct;
}

export function frameCount(cfg) {
  return Math.round(cfg.fps * cfg.durationSec);
}

export function ffmpegArgs(cfg) {
  const args = [
    '-y',
    '-f', 'image2pipe',
    '-framerate', String(cfg.fps),
    '-i', '-',
  ];
  if (cfg.audioPath) args.push('-i', cfg.audioPath);
  args.push('-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18');
  if (cfg.audioPath) args.push('-c:a', 'aac', '-shortest');
  args.push(cfg.outPath);
  return args;
}

/**
 * Guard against video.json drifting from the page's window.DURATION.
 * Tolerance: one frame, so `15` in JSON is accepted for `15.0` in the page.
 */
export function assertConfigMatchesPage(cfg, pageDuration) {
  const tolerance = 1 / cfg.fps;
  if (typeof pageDuration !== 'number' || !Number.isFinite(pageDuration)) {
    fail(`window.DURATION missing or not a number in ${cfg.htmlPath} (got ${pageDuration})`);
  }
  if (Math.abs(pageDuration - cfg.durationSec) > tolerance) {
    fail(
      `duration mismatch: video.json says ${cfg.durationSec}s but window.DURATION is `
      + `${pageDuration}s in ${cfg.htmlPath}`,
    );
  }
}
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd motion && npm test`
Expected: PASS — all config tests green.

- [ ] **Step 6: Commit**

```bash
git add motion/scripts/lib/config.mjs motion/tests/
git commit -m "feat(motion): video.json config loader with validation"
```

---

### Task 3: Browser helper + base template with deterministic `seek(t)`

**Files:**
- Create: `motion/scripts/lib/browser.mjs`
- Create: `motion/templates/base/index.html`
- Test: `motion/tests/template.test.mjs`

**Interfaces:**
- Consumes: nothing.
- Produces (Tasks 5/6/10 depend on these exact names):
  - `launchBrowser({ headless }?) -> Promise<Browser>` — tries system Chrome (`channel: 'chrome'`), retries with `--no-sandbox`, falls back to Playwright's bundled Chromium (± `--no-sandbox`); throws aggregated error only if all four attempts fail.
  - `openVideoPage(browser, cfg) -> Promise<{ page, duration }>` — opens `cfg.htmlPath`, waits for `window.seek`, reads `window.DURATION`, force-loads all document fonts (declared faces via `FontFace.load()`) then awaits `document.fonts.ready` — so first-draw canvas text never rasterizes with a fallback face — then injects `#controls { display: none !important }` so preview chrome never lands in a rendered frame or QA still (human previews of `index.html` in a real browser are unaffected).
  - `seekTo(page, t: number) -> Promise<void>`
  - `screenshotPNG(page) -> Promise<Buffer>`
  - Template contract: page defines `window.DURATION` (seconds) and pure `window.seek(t)`; 1920×1080 stage; Play/Replay preview via rAF.

- [ ] **Step 1: Write the failing tests**

`motion/tests/template.test.mjs`:

```js
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { launchBrowser, openVideoPage, seekTo, screenshotPNG } from '../scripts/lib/browser.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const TEMPLATE = join(ROOT, 'templates', 'base', 'index.html');

const cfg = {
  name: 'base', width: 1920, height: 1080, fps: 30, durationSec: 6,
  audio: null, audioPath: null, htmlPath: TEMPLATE,
  outDir: join(ROOT, 'templates', 'base', 'out'),
  outPath: join(ROOT, 'templates', 'base', 'out', 'base.mp4'),
};

async function withPage(fn) {
  let browser;
  try {
    browser = await launchBrowser();
  } catch (err) {
    return { skipped: true, reason: String(err) };
  }
  try {
    const { page, duration } = await openVideoPage(browser, cfg);
    return { result: await fn(page, duration) };
  } finally {
    await browser.close();
  }
}

test('template exposes seek(t) and window.DURATION matching the config', async (t) => {
  const out = await withPage(async (_page, duration) => {
    assert.equal(duration, cfg.durationSec);
  });
  if (out.skipped) return t.skip(out.reason);
});

test('seek is deterministic: same t yields byte-identical frames', async (t) => {
  const out = await withPage(async (page) => {
    await seekTo(page, 2.7);
    const a = await screenshotPNG(page);
    await seekTo(page, 4.1);   // move away
    await seekTo(page, 2.7);   // come back
    const b = await screenshotPNG(page);
    assert.ok(a.equals(b), 'seek(2.7) differs after seeking elsewhere — state leak');
  });
  if (out.skipped) return t.skip(out.reason);
});

test('seek is stateless backwards: seek(0) after playthrough matches fresh seek(0)', async (t) => {
  const out = await withPage(async (page) => {
    await seekTo(page, cfg.durationSec);
    await seekTo(page, 0);
    const after = await screenshotPNG(page);
    const fresh = await withPage(async (p) => {
      await seekTo(p, 0);
      return screenshotPNG(p);
    });
    if (fresh.skipped) return;
    assert.ok(after.equals(fresh.result), 'seek(0) after full playthrough differs from fresh seek(0)');
  });
  if (out.skipped) return t.skip(out.reason);
});

test('launchBrowser aggregates all four attempts into one actionable error', async () => {
  const { chromium } = await import('playwright');
  const original = chromium.launch;
  const calls = [];
  chromium.launch = async (opts) => {
    calls.push(opts);
    throw new Error(`boom-probe ${opts.channel ?? 'bundled'}`);
  };
  try {
    await assert.rejects(
      () => launchBrowser(),
      (err) => {
        assert.match(err.message, /all browser launch attempts failed/);
        assert.match(err.message, /system chrome:/);
        assert.match(err.message, /--no-sandbox/);
        assert.match(err.message, /playwright chromium/);
        return true;
      },
    );
    assert.equal(calls.length, 4, 'expected all four launch strategies to be tried');
    assert.equal(calls[0].channel, 'chrome');
    assert.ok(calls[1].args.includes('--no-sandbox'));
    assert.equal(calls[2].channel, undefined);
    assert.ok(calls[3].args.includes('--no-sandbox'));
  } finally {
    chromium.launch = original;
  }
});

test('template ships Play/Replay controls and the seek contract comment', () => {
  const html = readFileSync(TEMPLATE, 'utf8');
  assert.match(html, /id="play"/);
  assert.match(html, /id="replay"/);
  assert.match(html, /pure function of time/);
  assert.match(html, /window\.DURATION/);
  assert.match(html, /function onTwos/);
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd motion && npm test`
Expected: FAIL — cannot find `../scripts/lib/browser.mjs`.

- [ ] **Step 3: Implement `motion/scripts/lib/browser.mjs`**

```js
import { pathToFileURL } from 'node:url';

const BASE_ARGS = ['--disable-dev-shm-usage', '--hide-scrollbars'];

/**
 * Launch headless Chrome with detect-and-retry:
 *   1. system Chrome (channel: 'chrome')
 *   2. system Chrome with --no-sandbox (container/sandbox failures)
 *   3. Playwright's bundled Chromium
 *   4. bundled Chromium with --no-sandbox
 * Throws an aggregated error only if every attempt fails.
 */
export async function launchBrowser({ headless = true } = {}) {
  const { chromium } = await import('playwright');
  const attempts = [
    { label: 'system chrome', options: { channel: 'chrome', args: BASE_ARGS } },
    { label: 'system chrome --no-sandbox', options: { channel: 'chrome', args: [...BASE_ARGS, '--no-sandbox'] } },
    { label: 'playwright chromium', options: { args: BASE_ARGS } },
    { label: 'playwright chromium --no-sandbox', options: { args: [...BASE_ARGS, '--no-sandbox'] } },
  ];
  const errors = [];
  for (const { label, options } of attempts) {
    try {
      return await chromium.launch({ headless, ...options });
    } catch (err) {
      errors.push(`${label}: ${err.message}`);
    }
  }
  throw new Error(`all browser launch attempts failed:\n${errors.join('\n')}`);
}

/** Open a production page and verify its seek contract. */
export async function openVideoPage(browser, cfg) {
  const page = await browser.newPage({
    viewport: { width: cfg.width, height: cfg.height },
    deviceScaleFactor: 1,
  });
  await page.goto(pathToFileURL(cfg.htmlPath).href, { waitUntil: 'load' });
  await page.waitForFunction(() => typeof window.seek === 'function', null, { timeout: 10_000 });
  const duration = await page.evaluate(() => window.DURATION);
  await page.evaluate(async () => {
    // Force-load every declared face: canvas rasterizes at fillText time and
    // `document.fonts.ready` alone resolves without triggering lazy loads.
    await Promise.all([...document.fonts].map((f) => f.load().catch(() => {})));
    await document.fonts.ready;
  });
  // Hide preview chrome (Play/Replay/time readout) for every headless consumer —
  // renders, QA stills, and tests. Human browser previews of index.html are
  // unaffected (this style is injected only into the Playwright page); keeping
  // the rule here means productions ship the template's #controls untouched.
  await page.addStyleTag({ content: '#controls { display: none !important; }' });
  return { page, duration };
}

export async function seekTo(page, t) {
  await page.evaluate((seconds) => window.seek(seconds), t);
}

export async function screenshotPNG(page) {
  return page.screenshot({ type: 'png' });
}
```

- [ ] **Step 4: Create `motion/templates/base/index.html`**

```html
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>EthioSci motion template</title>
<!--
  EthioSci motion template — every frame is a pure function of time.

  CONTRACT (render.mjs depends on it):
    window.DURATION  total duration in seconds (must match video.json durationSec)
    window.seek(t)   draws the frame at time t (seconds). MUST be a pure function
                     of time: no requestAnimationFrame, no Date.now(), no unseeded
                     randomness. rAF is allowed only in the Play preview loop
                     below, which merely calls seek(t).
  Preview: open this file in a browser. Play/Replay drive seek(t) locally.
-->
<style>
  @font-face { font-family: 'Inter'; src: url('fonts/inter-latin-400-normal.woff2') format('woff2'); font-weight: 400; font-display: block; }
  @font-face { font-family: 'Inter'; src: url('fonts/inter-latin-700-normal.woff2') format('woff2'); font-weight: 700; font-display: block; }
  @font-face { font-family: 'Anton'; src: url('fonts/anton-latin-400-normal.woff2') format('woff2'); font-weight: 400; font-display: block; }
  @font-face { font-family: 'Spectral'; src: url('fonts/spectral-latin-400-normal.woff2') format('woff2'); font-weight: 400; font-display: block; }
  @font-face { font-family: 'JetBrains Mono'; src: url('fonts/jetbrains-mono-latin-400-normal.woff2') format('woff2'); font-weight: 400; font-display: block; }
  @font-face { font-family: 'Noto Sans Ethiopic'; src: url('fonts/noto-sans-ethiopic-ethiopic-400-normal.woff2') format('woff2'); font-weight: 400; font-display: block; }

  html, body { margin: 0; height: 100%; background: #1a1a1a; overflow: hidden; }
  #stage {
    position: absolute; inset: 0; margin: auto;
    width: 1920px; height: 1080px;
    transform-origin: center center;
    background: #0C0F0E;
  }
  #controls {
    position: fixed; left: 16px; bottom: 16px; z-index: 10;
    display: flex; gap: 8px; align-items: center;
    font: 14px/1 system-ui, sans-serif;
  }
  #controls button {
    padding: 8px 16px; border: 1px solid #14B8A6; border-radius: 6px;
    background: rgba(12, 15, 14, 0.85); color: #14B8A6; cursor: pointer;
  }
  #t { color: #6B7280; padding: 8px; font-variant-numeric: tabular-nums; }
</style>
</head>
<body>
<div id="stage"><canvas id="c" width="1920" height="1080"></canvas></div>
<div id="controls">
  <button id="play">Play</button>
  <button id="replay">Replay</button>
  <span id="t">0.00s</span>
</div>

<script>
'use strict';

window.DURATION = 6; // seconds — keep in sync with video.json durationSec

// ---- palette (see motion/MOTION.md) ----------------------------------------
const INK = '#0C0F0E';
const PAPER = '#FAFAFA';
const TEAL = '#14B8A6';
const TEAL_D = '#0D9488';

// ---- easings (named curves from MOTION.md) ---------------------------------
const easeOutExpo = (x) => (x >= 1 ? 1 : 1 - Math.pow(2, -10 * x));
const easeInOutCubic = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
// MOTION.md "Motion on twos": hold every change for 2 frames (15 slots/sec).
function onTwos(t) { return Math.floor(t * 15) / 15; }

/** Normalized progress of [t0,t1] at time t, clamped to [0,1]. */
function span(t, t0, t1) {
  return Math.min(1, Math.max(0, (t - t0) / (t1 - t0)));
}

/** mulberry32 PRNG — seeded, so seek(t) stays pure. */
function rng(seed) {
  let a = seed >>> 0;
  return function next() {
    a |= 0;
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ---- scenes -----------------------------------------------------------------
// Each scene draws itself for local time `lt` (seconds since scene start).
// Replace the starter scenes with production content; keep the signatures.

const scenes = [
  {
    start: 0, end: 3,
    draw(ctx, lt) {
      const p = easeOutExpo(span(lt, 0, 1.2));
      ctx.fillStyle = INK;
      ctx.fillRect(0, 0, 1920, 1080);
      ctx.save();
      ctx.globalAlpha = p;
      ctx.translate(960, 540);
      ctx.scale(0.9 + 0.1 * p, 0.9 + 0.1 * p);
      ctx.fillStyle = TEAL;
      ctx.font = '400 160px Anton, Impact, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('ETHIOSCI', 0, 0);
      ctx.restore();
    },
  },
  {
    start: 3, end: 6,
    draw(ctx, lt) {
      const p = easeInOutCubic(span(lt, 0, 1.5));
      ctx.fillStyle = INK;
      ctx.fillRect(0, 0, 1920, 1080);
      ctx.strokeStyle = TEAL;
      ctx.lineWidth = 8;
      const size = 200 + 300 * p;
      ctx.strokeRect(960 - size / 2, 540 - size / 2, size, size);
      ctx.fillStyle = PAPER;
      ctx.font = '400 48px Inter, system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('science, in code', 960, 540 + size / 2 + 80);
    },
  },
];

// ---- renderer ----------------------------------------------------------------
const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');

/** seek(t): draw the frame at time t seconds. Pure function of time. */
window.seek = function seek(t) {
  const time = Math.min(Math.max(onTwos(t), 0), window.DURATION);
  const scene = scenes.find((s) => time >= s.start && time < s.end) ?? scenes[scenes.length - 1];
  scene.draw(ctx, time - scene.start);
};

// ---- preview controls (never used during render) ----------------------------
let rafId = null;
let playStart = null;

function stopPlay() {
  if (rafId !== null) cancelAnimationFrame(rafId);
  rafId = null;
  playStart = null;
}

function tick(now) {
  if (playStart === null) playStart = now;
  const t = (now - playStart) / 1000;
  if (t >= window.DURATION) {
    window.seek(window.DURATION);
    document.getElementById('t').textContent = window.DURATION.toFixed(2) + 's';
    stopPlay();
    return;
  }
  window.seek(t);
  document.getElementById('t').textContent = t.toFixed(2) + 's';
  rafId = requestAnimationFrame(tick);
}

document.getElementById('play').addEventListener('click', () => {
  if (rafId !== null) { stopPlay(); return; }
  playStart = null;
  rafId = requestAnimationFrame(tick);
});

document.getElementById('replay').addEventListener('click', () => {
  stopPlay();
  window.seek(0);
  playStart = null;
  rafId = requestAnimationFrame(tick);
});

// ---- responsive preview scaling (render uses a 1920x1080 viewport) ----------
function fitStage() {
  const stage = document.getElementById('stage');
  const scale = Math.min(window.innerWidth / 1920, window.innerHeight / 1080);
  stage.style.transform = `scale(${scale})`;
}
window.addEventListener('resize', fitStage);
fitStage();

window.seek(0);
</script>
</body>
</html>
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd motion && npm test`
Expected: PASS — template contract + determinism tests green. On this machine Chrome and cached Chromium both exist, so browser tests must RUN (not skip) and pass.

- [ ] **Step 6: Commit**

```bash
git add motion/scripts/lib/browser.mjs motion/templates/base/index.html motion/tests/template.test.mjs
git commit -m "feat(motion): browser helper and deterministic base template"
```

---

### Task 4: Offline font bundling

**Files:**
- Create: `motion/scripts/fonts.mjs`
- Test: `motion/tests/fonts.test.mjs`

**Interfaces:**
- Consumes: `@fontsource/*` packages from Task 1's `node_modules`.
- Produces: `motion/templates/base/fonts/*.woff2` matching exactly the filenames in the template's `@font-face` rules; `npm run fonts` is idempotent.

- [ ] **Step 1: Write the failing test**

`motion/tests/fonts.test.mjs`:

```js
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd motion && npm test`
Expected: FAIL — `missing ...fonts/inter-latin-400-normal.woff2`.

- [ ] **Step 3: Discover actual fontsource filenames**

Run:
```bash
ls node_modules/@fontsource/inter/files/ | grep -E "latin-(400|700)-normal.woff2"
ls node_modules/@fontsource/anton/files/ | grep latin-400-normal.woff2
ls node_modules/@fontsource/spectral/files/ | grep latin-400-normal.woff2
ls node_modules/@fontsource/jetbrains-mono/files/ | grep latin-400-normal.woff2
ls node_modules/@fontsource/noto-sans-ethiopic/files/ | grep ethiopic-400-normal.woff2
```
Expected: each prints the matching `.woff2` filename. **If any real name differs from the `REQUIRED` list, update BOTH the test list and the manifest in Step 4 to the real name — the file listing is the truth, never guess.**

- [ ] **Step 4: Implement `motion/scripts/fonts.mjs`**

```js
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
```

- [ ] **Step 5: Run `npm run fonts` then the test**

Run: `cd motion && npm run fonts && npm test`
Expected: six `fonts: ...` lines, then all tests PASS including the font test.

- [ ] **Step 6: Commit**

```bash
git add motion/scripts/fonts.mjs motion/tests/fonts.test.mjs motion/templates/base/fonts/
git commit -m "feat(motion): bundle offline woff2 fonts for renders"
```

---

### Task 5: Render pipeline (TDD)

**Files:**
- Create: `motion/scripts/render.mjs`
- Create: `motion/tests/fixtures/mismatch/video.json`
- Create: `motion/tests/fixtures/mismatch/index.html`
- Test: `motion/tests/render.test.mjs`

**Interfaces:**
- Consumes: `loadConfig`, `frameCount`, `ffmpegArgs`, `assertConfigMatchesPage`, `ConfigError` (Task 2); `launchBrowser`, `openVideoPage`, `seekTo`, `screenshotPNG` (Task 3).
- Produces:
  - `renderVideo(name, { rootDir?, only?, preview? }) -> Promise<{ frames, outPath|null, pngs }>` — `only`: array of frame indices written as PNGs to `out/frames/` (no encode); `preview: true`: seeks every frame without encoding.
  - CLI: `node scripts/render.mjs <name> [--frames i,j,k] [--preview]` (run from `motion/`).

- [ ] **Step 1: Create mismatch fixtures**

`motion/tests/fixtures/mismatch/video.json`:

```json
{ "width": 320, "height": 180, "fps": 30, "durationSec": 0.5 }
```

`motion/tests/fixtures/mismatch/index.html`:

```html
<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>mismatch</title></head>
<body><canvas id="c" width="320" height="180"></canvas>
<script>
window.DURATION = 9; // deliberately != video.json durationSec (0.5)
const ctx = document.getElementById('c').getContext('2d');
window.seek = function seek(t) { ctx.fillStyle = '#111'; ctx.fillRect(0, 0, 320, 180); };
window.seek(0);
</script>
</body></html>
```

- [ ] **Step 2: Write the failing tests**

`motion/tests/render.test.mjs`:

```js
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
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd motion && npm test`
Expected: FAIL — cannot find `../scripts/render.mjs`.

- [ ] **Step 4: Implement `motion/scripts/render.mjs`**

```js
#!/usr/bin/env node
/**
 * Render a production to MP4: seek(i/fps) per frame -> PNG -> FFmpeg (pipe).
 *
 * Usage (from motion/):
 *   node scripts/render.mjs <name>                 encode out/<name>.mp4
 *   node scripts/render.mjs <name> --frames 0,30,90 QA stills only (no encode)
 *   node scripts/render.mjs <name> --preview        seek every frame, no encode
 */
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import {
  loadConfig, frameCount, ffmpegArgs, assertConfigMatchesPage, resolveVideoDir, ConfigError,
} from './lib/config.mjs';
import { launchBrowser, openVideoPage, seekTo, screenshotPNG } from './lib/browser.mjs';

const MOTION_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');

/** Encode (or probe) one production. Returns { frames, outPath, pngs }. */
export async function renderVideo(name, { rootDir = MOTION_ROOT, only = null, preview = false } = {}) {
  const cfg = loadConfig(resolveVideoDir(rootDir, name));

  const browser = await launchBrowser();
  try {
    const { page, duration } = await openVideoPage(browser, cfg);
    assertConfigMatchesPage(cfg, duration);

    const total = frameCount(cfg);

    if (only) {
      // QA stills: no ffmpeg, PNGs land in out/frames/
      const framesDir = join(cfg.outDir, 'frames');
      mkdirSync(framesDir, { recursive: true });
      const pngs = [];
      for (const i of only) {
        await seekTo(page, i / cfg.fps);
        const buf = await screenshotPNG(page);
        const path = join(framesDir, `frame-${String(i).padStart(5, '0')}.png`);
        writeFileSync(path, buf);
        pngs.push(path);
        console.log(`frame ${i} (t=${(i / cfg.fps).toFixed(4)}s) -> ${path}`);
      }
      await page.close();
      return { frames: only.length, outPath: null, pngs };
    }

    if (preview) {
      for (let i = 0; i < total; i++) {
        await seekTo(page, i / cfg.fps);
        await screenshotPNG(page); // forces paint; catches seek() runtime errors
      }
      await page.close();
      console.log(`preview ok: ${total} frames sought, no encode`);
      return { frames: total, outPath: null, pngs: [] };
    }

    // Encode: pipe PNG screenshots straight into FFmpeg stdin.
    mkdirSync(cfg.outDir, { recursive: true });
    const ff = spawn('ffmpeg', ['-y', ...ffmpegArgs(cfg)], {
      stdio: ['pipe', 'ignore', 'pipe'],
    });
    let ffErr = '';
    let ffSpawnErr = null;
    let ffClosed = false;
    // 'error' (e.g. ENOENT) must reject via the normal path, not crash the process.
    ff.on('error', (err) => { ffSpawnErr = err; });
    const ffClosedPromise = new Promise((r) => ff.once('close', (code) => {
      ffClosed = true;
      r(code);
    }));
    ff.stderr.on('data', (chunk) => { ffErr += chunk; });
    const dieErr = () => {
      const e = new Error(
        ffSpawnErr
          ? `ffmpeg not found: ${ffSpawnErr.message}`
          : `ffmpeg exited during encode:\n${ffErr.slice(-2000)}`,
      );
      e.isFfmpegDeath = true; // same class as stdin EPIPE: report via code/stderr path
      return e;
    };

    const writeError = await new Promise((resolvePromise) => {
      let settled = null;
      ff.stdin.on('error', (err) => {
        err.isFfmpegDeath = true; // EPIPE etc: consumer gone, not a seek bug
        settled = settled ?? err;
      });
      (async () => {
        try {
          for (let i = 0; i < total; i++) {
            if (ffClosed || ffSpawnErr) throw dieErr();
            await seekTo(page, i / cfg.fps);
            const buf = await screenshotPNG(page);
            if (!ff.stdin.write(buf)) {
              // backpressure — but never wait forever if ffmpeg already died
              await Promise.race([
                new Promise((r) => ff.stdin.once('drain', r)),
                ffClosedPromise,
              ]);
              if (ffClosed) throw dieErr();
            }
          }
          if (!ffClosed) ff.stdin.end();
        } catch (err) {
          ff.stdin.destroy();
          settled = settled ?? err;
        } finally {
          resolvePromise(settled);
        }
      })();
    });

    const code = await ffClosedPromise;
    await page.close();

    if (ffSpawnErr) throw new Error(`ffmpeg not found: ${ffSpawnErr.message}`);
    if (writeError && !writeError.isFfmpegDeath) throw writeError;
    if (code !== 0) throw new Error(`ffmpeg exited ${code}:\n${ffErr.slice(-2000)}`);
    if (writeError) throw writeError;

    console.log(`rendered ${total} frames -> ${cfg.outPath}`);
    return { frames: total, outPath: cfg.outPath, pngs: [] };
  } finally {
    await browser.close();
  }
}

// ---- CLI --------------------------------------------------------------------
const invokedDirectly =
  process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href;

if (invokedDirectly) {
  const [, , name, ...flags] = process.argv;
  if (!name || name.startsWith('--')) {
    console.error('usage: node scripts/render.mjs <name> [--frames i,j,k] [--preview]');
    process.exit(2);
  }
  const framesFlag = flags.indexOf('--frames');
  let only = null;
  if (framesFlag !== -1) {
    only = (flags[framesFlag + 1] ?? '').split(',').map((s) => Number.parseInt(s, 10));
    if (only.some((n) => !Number.isInteger(n) || n < 0)) {
      console.error('--frames expects comma-separated non-negative integers');
      process.exit(2);
    }
  }
  const preview = flags.includes('--preview');

  renderVideo(name, { only, preview })
    .then((result) => {
      if (result.outPath) console.log(result.outPath);
    })
    .catch((err) => {
      console.error(err instanceof ConfigError ? `config error: ${err.message}` : err);
      process.exit(1);
    });
}
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd motion && npm test`
Expected: PASS — render integration tests green (uses system Chrome or cached Chromium, system FFmpeg; no downloads).

- [ ] **Step 6: Commit**

```bash
git add motion/scripts/render.mjs motion/tests/render.test.mjs motion/tests/fixtures/mismatch/
git commit -m "feat(motion): deterministic headless render pipeline"
```

---

### Task 6: Frame extraction CLI

**Files:**
- Create: `motion/scripts/frame.mjs`
- Test: `motion/tests/frame.test.mjs`

**Interfaces:**
- Consumes: `loadConfig`, `ConfigError` (Task 2); `launchBrowser`, `openVideoPage`, `seekTo`, `screenshotPNG` (Task 3).
- Produces: `captureFrame(name, seconds, { rootDir? }) -> Promise<string>` returning the PNG path (`out/frames/frame-at-<t>s.png`); CLI `node scripts/frame.mjs <name> --at <seconds>`.

- [ ] **Step 1: Write the failing test**

`motion/tests/frame.test.mjs`:

```js
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, mkdtempSync, cpSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { captureFrame } from '../scripts/frame.mjs';

const FIXTURES = join(dirname(fileURLToPath(import.meta.url)), 'fixtures');

function withTiny() {
  const dir = mkdtempSync(join(tmpdir(), 'motion-frame-'));
  cpSync(join(FIXTURES, 'tiny'), join(dir, 'tiny'), { recursive: true });
  return dir;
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd motion && npm test`
Expected: FAIL — cannot find `../scripts/frame.mjs`.

- [ ] **Step 3: Implement `motion/scripts/frame.mjs`**

```js
#!/usr/bin/env node
/**
 * Extract a single QA still / poster frame at time t (seconds).
 *
 * Usage (from motion/):
 *   node scripts/frame.mjs <name> --at 7.5
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { loadConfig, assertConfigMatchesPage, resolveVideoDir, ConfigError } from './lib/config.mjs';
import { launchBrowser, openVideoPage, seekTo, screenshotPNG } from './lib/browser.mjs';

const MOTION_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');

export async function captureFrame(name, seconds, { rootDir = MOTION_ROOT } = {}) {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) {
    throw new ConfigError(`--at must be a non-negative number of seconds, got ${seconds}`);
  }
  const cfg = loadConfig(resolveVideoDir(rootDir, name));
  if (seconds > cfg.durationSec) {
    throw new ConfigError(`time ${seconds}s is beyond duration ${cfg.durationSec}s (${cfg.name})`);
  }

  const browser = await launchBrowser();
  try {
    const { page, duration } = await openVideoPage(browser, cfg);
    assertConfigMatchesPage(cfg, duration);
    await seekTo(page, seconds);
    const buf = await screenshotPNG(page);
    await page.close();

    const framesDir = join(cfg.outDir, 'frames');
    mkdirSync(framesDir, { recursive: true });
    const path = join(framesDir, `frame-at-${seconds}s.png`);
    writeFileSync(path, buf);
    return path;
  } finally {
    await browser.close();
  }
}

const invokedDirectly =
  process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href;

if (invokedDirectly) {
  const [, , name, ...flags] = process.argv;
  const atIdx = flags.indexOf('--at');
  if (!name || name.startsWith('--') || atIdx === -1) {
    console.error('usage: node scripts/frame.mjs <name> --at <seconds>');
    process.exit(2);
  }
  const seconds = Number.parseFloat(flags[atIdx + 1]);
  captureFrame(name, seconds)
    .then((path) => console.log(path))
    .catch((err) => {
      console.error(err instanceof ConfigError ? `config error: ${err.message}` : err);
      process.exit(1);
    });
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd motion && npm test`
Expected: PASS — all tests green.

- [ ] **Step 5: Commit**

```bash
git add motion/scripts/frame.mjs motion/tests/frame.test.mjs
git commit -m "feat(motion): single-frame QA extraction CLI"
```

---

### Task 7: Brand documents + fact-check script (TDD)

**Files:**
- Create: `motion/brand.md`
- Create: `motion/MOTION.md`
- Create: `motion/scripts/check-brand.mjs`
- Modify: `motion/package.json` (add `check:brand` script)
- Test: `motion/tests/brand.test.mjs`

**Interfaces:**
- Consumes: live design tokens (`dashboard/src/app/globals.css`), landing copy (`dashboard/src/app/(marketing)/page.tsx`).
- Produces: the single source of facts/style every production and QA pass reads; `npm run check:brand`.

- [ ] **Step 1: Add to `motion/package.json` scripts**

```json
"check:brand": "node scripts/check-brand.mjs"
```

- [ ] **Step 2: Write the failing test**

`motion/tests/brand.test.mjs`:

```js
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
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd motion && npm test`
Expected: FAIL — `brand.md` does not exist.

- [ ] **Step 4: Create `motion/brand.md`**

````markdown
# EthioSci — Brand Facts for Motion Graphics

Single source of truth for every word and number that appears in a video.
If a fact is not here, do not put it on screen. **No invented numbers,
stats, testimonials, or promises.**

## Identity

- **Product name:** EthioSci (never "EthioBio" — that rename is complete)
- **Tagline:** Science learning for Ethiopian Grades 7–12
- **URL:** https://ethiosci.app
- **Telegram bot:** @ethiobio_bot (legacy handle, keep exactly as written)
- **Positioning:** personalized science tutoring grounded in the Ethiopian
  national curriculum textbooks, with citations on every answer.

## Facts safe to animate

- Subjects: biology, chemistry, physics, mathematics
- Grades: 7–12
- Languages: Amharic and English (app and answers)
- Free for learners; sustained by grants and supporters
- Answers come from Ethiopian textbooks with citations
- Teacher tools: lesson-plan copilot, practice assignments, progress tracking
- Adaptive quizzing: difficulty adapts to the student's answers, with an
  explanation after every question
- Works on Telegram (@ethiobio_bot) with low data usage

## Colors (from `dashboard/src/app/globals.css`)

| Token | Hex | Use |
|---|---|---|
| paper | `#FAFAFA` | light canvas, light text on ink |
| teal | `#14B8A6` | primary accent, highlights, wordmark |
| teal-dark | `#0D9488` | hover / pressed / secondary accent |
| ink | `#0C0F0E` | dark video canvas, text on paper |
| focus | `#0284C7` | focus rings only (sparingly); replaced `#0EA5E9` (failed WCAG, 2.66:1) |
| error | `#DC2626` | error states only — never decoration; replaced `#EF4444` |

## Fonts

- Display / kinetic type: **Anton** (fallback Impact, Arial Black)
- UI / body: **Inter**
- Editorial pull-quote: **Spectral**
- Code: **JetBrains Mono**
- Amharic: **Noto Sans Ethiopic** (mandatory for all Ethiopic text)

## Voice

- Direct, encouraging, factual. Plain English.
- Banned: hype superlatives ("revolutionary", "world-class"), fake urgency,
  exclamation stacks.

## Legacy identifiers

`ethiobio_*` infrastructure names (bot handle, image tags) appear only where
factually required, e.g. `@ethiobio_bot`. Never in the EthioSci wordmark.
````

- [ ] **Step 5: Create `motion/MOTION.md`**

````markdown
# EthioSci — Motion Rules

Every motion skill and every production reads this file first
(`brand-intake` format). Rules are constraints, not suggestions.

## Canvas

- Default: 1920×1080, 30 fps. Social variants derived via `reel-export`.
- Dark variant (preferred for video): canvas `#0C0F0E`, text `#FAFAFA`,
  accents `#14B8A6` / `#0D9488`.
- Light variant (brand-surface parity): canvas `#FAFAFA`, text `#0C0F0E`,
  accents `#14B8A6` / `#0D9488`.
- Never more than two accent colors on screen at once.

## Type

- Kinetic display: Anton, uppercase, tight tracking (−0.01em to −0.02em).
- Body/UI: Inter 400/700. Editorial moments: Spectral.
- Amharic: Noto Sans Ethiopic only. **Whole-word animation only — never
  letter-split or per-character stagger Ethiopic glyphs.**
- Type scales on the 1920×1080 stage: display 96–200px, subhead 48–64px,
  caption 28–36px.

## Timing & easing

- Named easings (implement once, reuse everywhere):
  - `easeOutExpo` ≈ `cubic-bezier(.22,1,.36,1)` — entrances, type reveals
  - `easeInOutCubic` — morphs, camera moves
- Motion on twos: step visual changes at 15 fps inside a 30 fps render so
  each change holds 2 frames — snappy, deliberate motion.
- Beat length: 2–4 seconds per scene in a 15–30s piece; hold the final
  branding card ≥ 1.5s.
- Cuts beat-hard; morphs and translates beat-soft. No cross-fades longer
  than 0.4s.

## Determinism (contract)

- Every frame is `seek(t)`: a pure function of time. No `requestAnimationFrame`,
  no `Date.now()`, no network, no unseeded randomness inside `seek`.
- rAF exists only in the preview Play loop.
- Randomness uses the seeded `rng(seed)` helper from the base template.

## Banned defaults

- Glow / bloom / lens flare
- Typewriter text reveal
- Lorem ipsum or placeholder copy
- Stock gradients (purple-blue tech gradient, neon mesh)
- Invented statistics, counters, or testimonials
- Default browser fonts in final frames
- Letter-splitting Ethiopic text

## QA checklist (every production)

1. Extract mid-scene frames (`node scripts/frame.mjs <name> --at <t>`).
2. Colors match the palette table above.
3. Every word matches `brand.md` verbatim — no paraphrased claims.
4. Amharic frames show Ethiopic glyphs in Noto Sans Ethiopic (no tofu).
5. `seek(t)` determinism test passes (`npm test`).
6. No banned defaults visible.
````

- [ ] **Step 6: Implement `motion/scripts/check-brand.mjs`**

```js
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
```

- [ ] **Step 7: Run checks to verify they pass**

Run: `cd motion && npm run check:brand && npm test`
Expected: `check-brand: ok`, all tests PASS.

- [ ] **Step 8: Fact-check against live sources (verification)**

Open `motion/brand.md` next to `dashboard/src/app/(marketing)/page.tsx` and `dashboard/src/app/globals.css`. Confirm every hex and copy fact matches the live sources; fix discrepancies before committing.

- [ ] **Step 9: Commit**

```bash
git add motion/brand.md motion/MOTION.md motion/scripts/check-brand.mjs motion/tests/brand.test.mjs motion/package.json
git commit -m "feat(motion): brand facts and motion rules with structural check"
```

---

### Task 8: Workflow documentation + agent discoverability

**Files:**
- Create: `motion/WORKFLOW.md`
- Create: `.opencode/rules/motion.md`
- Modify: `AGENTS.md` (Module Index row)
- Test: `motion/tests/workflow.test.mjs`

**Interfaces:**
- Consumes: CLI surfaces from Tasks 5/6, scripts from Tasks 4/7, skills from Task 9.
- Produces: the document future sessions follow to produce a video without reading this plan.

- [ ] **Step 1: Write the failing test**

`motion/tests/workflow.test.mjs`:

```js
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
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd motion && npm test`
Expected: FAIL — `missing motion/WORKFLOW.md`.

- [ ] **Step 3: Create `motion/WORKFLOW.md`**

````markdown
# EthioSci Motion Graphics — Workflow

Produce a brand-accurate video in one agent session. Every frame is code:
a pure `seek(t)` function rendered by headless Chrome → FFmpeg.

Read `brand.md` (facts) and `MOTION.md` (style) before writing any frame.

## Prerequisites

Node 24+, FFmpeg, Chrome or Chromium, and the motion skills:

```bash
npx skills add charlie947/motion-graphics-skills   # refresh source; vendored copy lives in .agents/skills/
cd motion && npm install && npm run fonts          # once per clone
```

## Pipeline

### 1. Brief

Write `motion/videos/<name>/brief.md`: audience, duration, aspect, scenes with
timings, and exact copy. Copy must come verbatim from `brand.md`. The
`motion-brief-writer` skill helps. Keep the brief beside the code.

### 2. Build

```bash
cp -r motion/templates/base motion/videos/<name>    # fonts travel with it
```

Edit `motion/videos/<name>/index.html`:

- set `window.DURATION` and create `motion/videos/<name>/video.json`
  (e.g. `{ "width": 1920, "height": 1080, "fps": 30, "durationSec": 15 }`)
- replace the starter scenes; keep the `seek(t)` purity contract
- follow `MOTION.md` easings, palette, and banned-defaults list

### 3. Preview

Open `motion/videos/<name>/index.html` in a browser. Play/Replay drive
`seek(t)` locally. Iterate with plain-English notes: "slow the morph in scene 3",
"use these hex codes", "make the kinetic type more aggressive".

### 4. QA

```bash
cd motion && npm test                    # determinism + contract tests
node scripts/frame.mjs <name> --at 7.5   # mid-scene still
npm run check:brand                      # brand.md/MOTION.md intact
```

Score extracted frames against the `MOTION.md` QA checklist; self-correct and
extract again. Check Amharic frames render Ethiopic glyphs (no tofu boxes).

### 5. Render

```bash
cd motion && node scripts/render.mjs <name>            # -> videos/<name>/out/<name>.mp4
node scripts/render.mjs <name> --frames 0,30,90        # QA stills, no encode
node scripts/render.mjs <name> --preview               # seek every frame, no encode
```

Verify: `ffprobe -v error -show_entries format=duration -of csv=p=0 out/<name>.mp4`

### 6. Polish & variants

- Aspect/length variants: `reel-export` skill (1080×1920), or change
  `video.json` + stage size.
- Effect vocabulary: `motion-effects`; explainers: `vox-explainer`;
  launches: `launch-video`.
- Audio: v1 is silent. Drop a licensed file into the production folder and set
  `"audio": "bed.mp3"` in `video.json` — the renderer muxes it
  (`-c:a aac -shortest`).

## Rules

- Outputs (`out/`, `frames/`) are gitignored build artifacts; sources
  (`index.html`, `video.json`, `brief.md`) are committed.
- Never render from a CDN-dependent page: fonts come from `npm run fonts`.
- A duration mismatch between `video.json` and `window.DURATION` aborts render.
- Skills live in `.agents/skills/`: `motion-brief-writer`, `launch-video`,
  `vox-explainer`, `motion-effects`, `animated-chart`, `reel-export`,
  `brand-intake`.

## Worked example

`motion/videos/showreel-15s/` — 15s 1920×1080 showreel built by this pipeline.
````

> **Erratum (Task 11 round 2, commit 521527b):** `WORKFLOW.md` gained gap-fix
> content after the second production validated it: §4 test-authoring checklist
> (the five assertions a `tests/<name>.test.mjs` must make, with the showreel
> test as model), §2 bullets (keep `#controls`/preview/`fitStage` untouched —
> `browser.mjs` `openVideoPage` hides chrome centrally; the scene block inherits
> named easings + `onTwos` from the template skeleton), §5 `--frames`/`--at`
> output paths, conditional Amharic QA line, autonomous-brief note in §1
> (`motion-brief-writer` is interactive), uppercase-typography rule in Rules.
> `workflow.test.mjs` needles += `out/frames`, `onTwos`, `determinism`.

- [ ] **Step 4: Create `.opencode/rules/motion.md`**

````markdown
# Motion graphics

Video production for EthioSci lives in `motion/`. Full pipeline:
`motion/WORKFLOW.md` (read it before producing or editing any video).

- Brand facts: `motion/brand.md` · Style rules: `motion/MOTION.md`
- Build: edit `motion/videos/<name>/index.html` (pure `seek(t)` contract)
- QA: `cd motion && npm test` + `node scripts/frame.mjs <name> --at <t>`
- Render: `cd motion && node scripts/render.mjs <name>` -> `out/<name>.mp4`
- Skills: `.agents/skills/` (motion-graphics pack: launch-video, vox-explainer,
  motion-effects, reel-export, ...)
````

- [ ] **Step 5: Add the AGENTS.md Module Index row**

In `AGENTS.md`, inside the Module Index table, add this row:

```
| `motion/WORKFLOW.md` | Producing motion graphics / videos (showreels, explainers) |
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd motion && npm test`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add motion/WORKFLOW.md .opencode/rules/motion.md AGENTS.md motion/tests/workflow.test.mjs
git commit -m "docs(motion): workflow doc and agent discoverability hooks"
```

---

### Task 9: Vendor the motion-graphics skills

**Files:**
- Modify: `.agents/skills/` (13 new skill folders), `skills-lock.json`
- Test: `motion/tests/skills.test.mjs`

**Interfaces:**
- Consumes: `npx skills` CLI (project scope — CLI writes `.agents/skills/` + `skills-lock.json`; vendored copies land in `.agents/skills/` per spec §109, via the brief's copy fallback if the CLI target differs).
- Produces: motion skills available to every future session.

- [ ] **Step 1: Write the failing test**

`motion/tests/skills.test.mjs`:

```js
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd motion && npm test`
Expected: FAIL — `missing .../.agents/skills/brand-intake/SKILL.md`.

- [ ] **Step 3: Install the skill pack (project scope)**

Run: `npx skills add charlie947/motion-graphics-skills -y`
Expected: installs into `.agents/skills/`, updates `skills-lock.json`.

If the CLI installs globally instead (skills not under `.agents/skills/`), locate
them (`npx skills ls`, `~/.claude/skills`, `~/.opencode/skills`), copy the 13
folders into `.agents/skills/`, and confirm each keeps its LICENSE/attribution.

- [ ] **Step 4: Verify install contents**

Run: `ls .agents/skills/ | grep -E "brand-intake|launch-video|vox-explainer|reel-export|motion-effects|motion-brief-writer"`
Expected: all six names present, each with `SKILL.md`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd motion && npm test`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add .agents/skills/ skills-lock.json motion/tests/skills.test.mjs
git commit -m "feat(motion): vendor motion-graphics skill pack"
```

---

### Task 10: First production — `showreel-15s`

**Files:**
- Create: `motion/videos/showreel-15s/{brief.md,video.json,index.html}` (seeded from template)
- Test: `motion/tests/showreel.test.mjs`

**Interfaces:**
- Consumes: base template (Task 3), fonts (Task 4), config/browser libs (Tasks 2–3), render/frame CLIs (Tasks 5–6), `brand.md`/`MOTION.md` (Task 7).
- Produces: the worked example `WORKFLOW.md` references; end-to-end validation (spec §12).

- [ ] **Step 1: Write the failing tests**

`motion/tests/showreel.test.mjs`:

```js
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadConfig } from '../scripts/lib/config.mjs';
import { launchBrowser, openVideoPage, seekTo, screenshotPNG } from '../scripts/lib/browser.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const PROD = join(ROOT, 'videos', 'showreel-15s');

const AMHARIC = 'በአማርኛ እና በእንግሊዝኛ'; // literal Ethiopic chars — \u escapes garbled this string

test('showreel config: 1920x1080 @ 30fps, 15s', () => {
  const cfg = loadConfig(PROD);
  assert.equal(cfg.width, 1920);
  assert.equal(cfg.height, 1080);
  assert.equal(cfg.fps, 30);
  assert.equal(cfg.durationSec, 15);
});

test('showreel uses only brand.md copy — required present, banned absent', () => {
  const html = readFileSync(join(PROD, 'index.html'), 'utf8');
  const required = [
    'ETHIOSCI', 'BIOLOGY', 'CHEMISTRY', 'PHYSICS', 'MATHEMATICS',
    'GRADES 7\u201312', AMHARIC,
    'Textbook answers with citations', 'Adaptive quizzes', 'Lesson-plan copilot',
    'Free for learners', 'ethiosci.app', '@ethiobio_bot',
  ];
  for (const s of required) {
    assert.ok(html.includes(s), `showreel missing copy: ${s}`);
  }
  const banned = ['revolutionary', 'world-class', 'lorem', 'act now'];
  for (const b of banned) {
    assert.ok(!html.toLowerCase().includes(b.toLowerCase()), `banned copy present: ${b}`);
  }
});

test('showreel: duration, fonts (no tofu), and deterministic seek', async (t) => {
  let browser;
  try {
    browser = await launchBrowser();
  } catch (err) {
    return t.skip(String(err));
  }
  try {
    const cfg = loadConfig(PROD);
    const { page, duration } = await openVideoPage(browser, cfg);
    assert.equal(duration, 15, 'window.DURATION must be 15');

    const fontsOk = await page.evaluate(async () => {
      await document.fonts.load('64px "Noto Sans Ethiopic"', '\u1260\u121B\u122D');
      await document.fonts.load('64px Anton', 'ETHIOSCI');
      return {
        ethiopic: document.fonts.check('64px "Noto Sans Ethiopic"', '\u1260\u121B\u122D'),
        anton: document.fonts.check('64px Anton', 'ETHIOSCI'),
      };
    });
    assert.ok(fontsOk.ethiopic, 'Noto Sans Ethiopic failed to load — Amharic would be tofu');
    assert.ok(fontsOk.anton, 'Anton failed to load');

    // determinism across the showreel (mid-scene3 -> mid-scene5 -> back)
    await seekTo(page, 6.75);
    const a = await screenshotPNG(page);
    await seekTo(page, 12.9);
    await seekTo(page, 6.75);
    const b = await screenshotPNG(page);
    assert.ok(a.equals(b), 'showreel seek(6.75) differs after seeking elsewhere');

    await page.close();
  } finally {
    await browser.close();
  }
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd motion && npm test`
Expected: FAIL — `missing .../videos/showreel-15s/video.json` (or index.html).

- [ ] **Step 3: Seed the production from the template**

```bash
cp -r motion/templates/base motion/videos/showreel-15s
rm -rf motion/videos/showreel-15s/out
```

- [ ] **Step 4: Write `motion/videos/showreel-15s/video.json`**

```json
{ "width": 1920, "height": 1080, "fps": 30, "durationSec": 15 }
```

- [ ] **Step 5: Write `motion/videos/showreel-15s/brief.md`**

````markdown
# showreel-15s — EthioSci 15s showreel

**Audience:** prospective users, partners, supporters (landing page, social).
**Format:** 1920×1080, 30 fps, 15 s, silent. Dark variant (`#0C0F0E` canvas).
**Voice:** direct, factual — every word verbatim from `brand.md`.

## Scene board

| # | Time | Visual | Copy (verbatim from brand.md) |
|---|---|---|---|
| 1 | 0.0–2.5s | Wordmark assembles: letters rise staggered on `easeOutExpo`, teal underline sweeps | `ETHIOSCI` + `Science learning for Ethiopian Grades 7–12` |
| 2 | 2.5–5.5s | Four subject beats, square→circle morph per beat (`easeInOutCubic`), segment ticks fill | `BIOLOGY` / `CHEMISTRY` / `PHYSICS` / `MATHEMATICS` |
| 3 | 5.5–8.0s | Grade band drops in; teal band wipes; Amharic reveals whole-word (never letter-split) | `GRADES 7–12` + `በአማርኛ እና በእንግሊዝኛ` |
| 4 | 8.0–11.5s | Three hard-cut lines with mono indices and growing underlines | `Textbook answers with citations` / `Adaptive quizzes` / `Lesson-plan copilot` |
| 5 | 11.5–15.0s | End card assembles, holds ≥1.5s | `ETHIOSCI` / `Free for learners` / `ethiosci.app` / `@ethiobio_bot on Telegram` |

## Constraints

- Palette only: `#0C0F0E`, `#FAFAFA`, `#14B8A6` (+ `#0D9488` if needed).
- Motion on twos; scene beats 2–4 s; no banned defaults (MOTION.md).
- Deterministic `seek(t)`; onTwos quantization at the top of `seek`.
````

- [ ] **Step 6: Write `motion/videos/showreel-15s/index.html`**

Seed from the template (Step 3), then: keep `<head>`, `@font-face` block, `#stage`, `#controls`, the preview-controls code and `fitStage` exactly as the template has them; set `window.DURATION = 15`; replace the palette/easings/scenes/`seek` section between the `'use strict';` line and the `// ---- preview controls` marker with:

```js
window.DURATION = 15; // must match video.json durationSec

// ---- palette + easings (MOTION.md) -----------------------------------------
const INK = '#0C0F0E';
const PAPER = '#FAFAFA';
const TEAL = '#14B8A6';

const easeOutExpo = (x) => (x >= 1 ? 1 : 1 - Math.pow(2, -10 * x));
const easeInOutCubic = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
function span(t, t0, t1) { return Math.min(1, Math.max(0, (t - t0) / (t1 - t0))); }
/** Motion on twos: quantize to 1/15 s so each change holds 2 frames at 30fps. */
function onTwos(t) { return Math.floor(t * 15) / 15; }

const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');

function clear() { ctx.fillStyle = INK; ctx.fillRect(0, 0, 1920, 1080); }

function text(str, { x, y, size, font = 'Inter', weight = 400, color = PAPER, align = 'center', alpha = 1 }) {
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.fillStyle = color;
  ctx.textAlign = align;
  ctx.textBaseline = 'middle';
  ctx.font = `${weight} ${size}px ${font}, sans-serif`;
  ctx.fillText(str, x, y);
  ctx.restore();
}

// ---- Scene 1: 0.0–2.5s — wordmark assembles --------------------------------
function scene1(lt) {
  clear();
  const chars = [...'ETHIOSCI'];
  ctx.save();
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.font = '400 190px Anton, Impact, sans-serif';
  const gap = 8;
  const widths = chars.map((ch) => ctx.measureText(ch).width);
  const total = widths.reduce((a, b) => a + b, 0) + gap * (chars.length - 1);
  let cx = 960 - total / 2;
  chars.forEach((ch, i) => {
    const p = easeOutExpo(span(lt, 0.1 + i * 0.1, 0.8 + i * 0.1));
    ctx.save();
    ctx.globalAlpha = Math.min(1, p * 1.6);
    ctx.fillStyle = (i === 0 || i === chars.length - 1) ? TEAL : PAPER;
    ctx.fillText(ch, cx + widths[i] / 2, 540 + (1 - p) * 100);
    ctx.restore();
    cx += widths[i] + gap;
  });
  ctx.restore();
  const sw = easeOutExpo(span(lt, 1.0, 1.9));
  ctx.fillStyle = TEAL;
  ctx.fillRect(960 - 430 * sw, 690, 860 * sw, 10);
  text('Science learning for Ethiopian Grades 7–12', {
    x: 960, y: 775, size: 44, font: 'Spectral',
    alpha: easeOutExpo(span(lt, 1.6, 2.3)),
  });
}

// ---- Scene 2: 2.5–5.5s — four subject beats --------------------------------
const SUBJECTS = ['BIOLOGY', 'CHEMISTRY', 'PHYSICS', 'MATHEMATICS'];
function scene2(lt) {
  clear();
  const slot = Math.min(3, Math.floor(lt / 0.75));
  const slotT = lt - slot * 0.75;
  const p = easeInOutCubic(span(slotT, 0, 0.45));
  const alpha = p * (1 - span(slotT, 0.6, 0.75));
  const cx = 960;
  const cy = 470;
  const size = 300 * (0.6 + 0.4 * p);
  const morph = easeInOutCubic(span(slotT, 0.1, 0.55));
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = TEAL;
  ctx.lineWidth = 10;
  ctx.beginPath();
  if (morph < 0.5) {
    ctx.rect(cx - size / 2, cy - size / 2, size, size);
  } else {
    ctx.arc(cx, cy, size / 2, 0, Math.PI * 2);
  }
  ctx.stroke();
  ctx.restore();
  text(SUBJECTS[slot], { x: cx, y: cy + 270, size: 92, font: 'Anton', alpha });
  for (let i = 0; i < 4; i++) {
    ctx.fillStyle = i === slot ? TEAL : 'rgba(250,250,250,0.25)';
    ctx.fillRect(660 + i * 160, 940, 140, 6);
  }
}

// ---- Scene 3: 5.5–8.0s — grades + Amharic ---------------------------------
function scene3(lt) {
  clear();
  text('GRADES 7–12', {
    x: 960, y: 430, size: 150, font: 'Anton',
    alpha: easeOutExpo(span(lt, 0.1, 0.9)),
  });
  const bw = easeInOutCubic(span(lt, 0.7, 1.4));
  ctx.fillStyle = TEAL;
  ctx.fillRect(960 - 700 * bw, 560, 1400 * bw, 150);
  // Amharic reveals WHOLE-WORD — never letter-split (MOTION.md)
  const p2 = easeOutExpo(span(lt, 1.1, 1.8));
  ctx.save();
  ctx.globalAlpha = p2;
  ctx.fillStyle = INK;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.font = '400 72px "Noto Sans Ethiopic", sans-serif';
  ctx.fillText('በአማርኛ እና በእንግሊዝኛ', 960, 635 + (1 - p2) * 20);
  ctx.restore();
}

// ---- Scene 4: 8.0–11.5s — three hard-cut pillars ---------------------------
const PILLARS = [
  { n: '01', s: 'Textbook answers with citations' },
  { n: '02', s: 'Adaptive quizzes' },
  { n: '03', s: 'Lesson-plan copilot' },
];
function scene4(lt) {
  clear();
  PILLARS.forEach((item, i) => {
    const t0 = 0.25 + i * 1.0;
    if (lt < t0) return; // hard cut
    const y = 340 + i * 200;
    text(item.n, { x: 560, y, size: 44, font: 'JetBrains Mono', color: TEAL, align: 'right' });
    text(item.s, { x: 620, y, size: 76, weight: 700, align: 'left' });
    ctx.fillStyle = 'rgba(20,184,166,0.35)';
    ctx.fillRect(560, y + 60, 800 * easeOutExpo(span(lt, t0, t0 + 0.6)), 3);
  });
  ctx.fillStyle = TEAL;
  ctx.fillRect(0, 1070, 1920 * span(lt, 0, 3.5), 10);
}

// ---- Scene 5: 11.5–15.0s — end card (hold ≥1.5s) ---------------------------
function scene5(lt) {
  clear();
  text('ETHIOSCI', { x: 960, y: 420, size: 170, font: 'Anton', color: TEAL, alpha: easeOutExpo(span(lt, 0.1, 0.8)) });
  const sw = easeOutExpo(span(lt, 0.4, 1.0));
  ctx.fillStyle = PAPER;
  ctx.fillRect(960 - 300 * sw, 530, 600 * sw, 6);
  text('Free for learners', { x: 960, y: 610, size: 56, font: 'Spectral', alpha: easeOutExpo(span(lt, 0.7, 1.3)) });
  text('ethiosci.app', { x: 960, y: 730, size: 48, font: 'JetBrains Mono', alpha: easeOutExpo(span(lt, 1.0, 1.5)) });
  text('@ethiobio_bot on Telegram', { x: 960, y: 810, size: 40, color: 'rgba(250,250,250,0.7)', alpha: easeOutExpo(span(lt, 1.3, 1.9)) });
}

// ---- seek(t): pure function of time ----------------------------------------
const scenes = [
  { start: 0, end: 2.5, draw: scene1 },
  { start: 2.5, end: 5.5, draw: scene2 },
  { start: 5.5, end: 8, draw: scene3 },
  { start: 8, end: 11.5, draw: scene4 },
  { start: 11.5, end: 15, draw: scene5 },
];

window.seek = function seek(t) {
  const time = Math.min(Math.max(onTwos(t), 0), window.DURATION);
  const scene = scenes.find((s) => time >= s.start && time < s.end) ?? scenes[scenes.length - 1];
  scene.draw(time - scene.start);
};
```

Also delete the template's unused `rng` helper ONLY if unused (it is unused here — remove to keep the file honest), and update the `<title>` to `EthioSci showreel 15s`.

- [ ] **Step 7: Run tests to verify they pass**

Run: `cd motion && npm test`
Expected: PASS — showreel config, copy, font, and determinism tests green.

- [ ] **Step 8: QA — extract mid-scene frames and review**

Run:
```bash
cd motion
node scripts/render.mjs showreel-15s --frames 37,120,202,292,390
```
(frame indices = scene midpoints: 1.25s, 4.0s, 6.75s, 9.75s, 13.0s at 30fps)

Then open each PNG in the browser Review pane and score against the `MOTION.md` QA checklist: palette only, brand copy verbatim, Amharic glyphs render (no tofu), no banned defaults, composition reads at a glance.

- [ ] **Step 9: Self-correct and re-extract**

For every failed checklist item: edit `index.html`, re-run Step 8's frame extraction, re-review. Loop until all five frames pass. (Expect at least one iteration — spacing/legibility fixes are normal.)

- [ ] **Step 10: Render and verify (spec §12 acceptance)**

Run:
```bash
cd motion && node scripts/render.mjs showreel-15s
ffprobe -v error -show_entries format=duration:stream=codec_name,width,height -of default=nw=1 videos/showreel-15s/out/showreel-15s.mp4
```
Expected: `rendered 450 frames -> .../showreel-15s.mp4`; ffprobe reports duration ≈ 15.0 (±0.3), `h264`, `1920`, `1080`.

Also preview the MP4 in the Review pane for a final visual pass.

- [ ] **Step 11: Commit (sources only — out/ is gitignored)**

```bash
git add motion/videos/showreel-15s/ motion/tests/showreel.test.mjs
git commit -m "feat(motion): first production — 15s EthioSci showreel"
git status --short   # must show NO files under motion/videos/showreel-15s/out/
```

---

### Task 11: Second production — `explainer-adaptive-quizzes` (workflow-sufficiency proof)

**Spec §12 acceptance:** "A second production (one feature explainer) can be created using only `WORKFLOW.md` + skills." This task is that proof: the implementer works from `motion/WORKFLOW.md` as its primary instruction source (it links `brand.md`/`MOTION.md`), exactly as a future session would — and reports `DONE_WITH_CONCERNS` if the doc is ever insufficient or ambiguous (that feedback is a task deliverable, not a failure).

**Files:**
- Create: `motion/videos/explainer-adaptive-quizzes/{brief.md,video.json,index.html}` (seeded from `templates/base/` per WORKFLOW.md §2)
- Test: `motion/tests/explainer.test.mjs`

**Interfaces:**
- Consumes: everything from Tasks 1–9, but reached **through `motion/WORKFLOW.md`**, not through this plan.
- Produces: a 10s feature explainer; evidence that WORKFLOW.md is sufficient.

- [ ] **Step 1: Write the failing test**

`motion/tests/explainer.test.mjs`:

```js
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadConfig } from '../scripts/lib/config.mjs';
import { launchBrowser, openVideoPage, seekTo, screenshotPNG } from '../scripts/lib/browser.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const PROD = join(ROOT, 'videos', 'explainer-adaptive-quizzes');

test('explainer config: 1920x1080 @ 30fps, 10s', () => {
  const cfg = loadConfig(PROD);
  assert.equal(cfg.width, 1920);
  assert.equal(cfg.height, 1080);
  assert.equal(cfg.fps, 30);
  assert.equal(cfg.durationSec, 10);
});

test('explainer uses only brand.md copy — required present, banned absent', () => {
  const html = readFileSync(join(PROD, 'index.html'), 'utf8');
  const required = [
    'Adaptive quizzing',
    "difficulty adapts to the student's answers",
    'an explanation after every question',
    'Free for learners',
    'ethiosci.app',
  ];
  for (const s of required) assert.ok(html.includes(s), `explainer missing copy: ${s}`);
  const banned = ['revolutionary', 'world-class', 'lorem', 'act now'];
  for (const b of banned) assert.ok(!html.toLowerCase().includes(b.toLowerCase()), `banned copy present: ${b}`);
});

test('explainer: duration and deterministic seek', async (t) => {
  let browser;
  try {
    browser = await launchBrowser();
  } catch (err) {
    return t.skip(String(err));
  }
  try {
    const cfg = loadConfig(PROD);
    const { page, duration } = await openVideoPage(browser, cfg);
    assert.equal(duration, 10, 'window.DURATION must be 10');
    await seekTo(page, 4.5);
    const a = await screenshotPNG(page);
    await seekTo(page, 9.2);
    await seekTo(page, 4.5);
    const b = await screenshotPNG(page);
    assert.ok(a.equals(b), 'explainer seek(4.5) differs after seeking elsewhere');
    await page.close();
  } finally {
    await browser.close();
  }
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd motion && npm test`
Expected: FAIL — `missing .../videos/explainer-adaptive-quizzes/video.json`.

- [ ] **Step 3: Read `motion/WORKFLOW.md` and build the production by following it**

Follow WORKFLOW.md §1–§3: write `brief.md`, `cp -r motion/templates/base motion/videos/explainer-adaptive-quizzes`, create `video.json`, author `index.html` with `window.DURATION = 10`.

`video.json`:

```json
{ "width": 1920, "height": 1080, "fps": 30, "durationSec": 10 }
```

`brief.md` scene board (copy verbatim from `brand.md` — every string below is a literal substring of it):

| # | Time | Visual | Copy (verbatim) |
|---|---|---|---|
| 1 | 0.0–2.0s | Title card: display type assembles on `easeOutExpo`, teal underline sweeps | `Adaptive quizzing` |
| 2 | 2.0–4.5s | Question card with three ascending difficulty bars stepping up beat by beat (geometric morph, `easeInOutCubic`) | `difficulty adapts to the student's answers` |
| 3 | 4.5–6.5s | Explanation panel reveals beneath the card (`easeOutExpo`) | `an explanation after every question` |
| 4 | 6.5–10.0s | End card assembles by 8.5s and holds ≥1.5s (MOTION.md hold rule) | `Free for learners` / `ethiosci.app` |

Constraints: palette from MOTION.md only; motion on twos; no banned defaults; pure `seek(t)` (keep the template's preview controls untouched); Amharic not used in this production (skip Ethiopic).

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd motion && npm test`
Expected: PASS — all tests green including explainer config/copy/determinism.

- [ ] **Step 5: QA — extract mid-scene frames and review**

Run: `cd motion && node scripts/render.mjs explainer-adaptive-quizzes --frames 30,97,165,247`
(midpoints: 1.0s, 3.25s, 5.5s, 8.25s at 30fps). Score each PNG against the `MOTION.md` QA checklist; fix, re-extract, re-review until all pass.

- [ ] **Step 6: Render and verify**

Run:
```bash
cd motion && node scripts/render.mjs explainer-adaptive-quizzes
ffprobe -v error -show_entries format=duration:stream=codec_name,width,height -of default=nw=1 videos/explainer-adaptive-quizzes/out/explainer-adaptive-quizzes.mp4
```
Expected: `rendered 300 frames -> ...mp4`; ffprobe duration ≈ 10.0 (±0.3), h264, 1920, 1080.

- [ ] **Step 7: Commit**

```bash
git add motion/videos/explainer-adaptive-quizzes/ motion/tests/explainer.test.mjs
git commit -m "feat(motion): second production — adaptive-quizzes explainer (workflow proof)"
```

In the report, include a **WORKFLOW.md sufficiency note**: every place the doc was ambiguous, wrong, or missing a step (empty list = doc is sufficient).

---

### Task 12: Final verification

**Files:**
- Modify: none (verification only); commits the plan document.

**Interfaces:**
- Consumes: everything.
- Produces: green suite + spec §12 acceptance evidence.

- [ ] **Step 1: Full test suite**

Run: `cd motion && npm test`
Expected: ALL tests PASS, no skips (Chrome + Chromium + FFmpeg all present).

- [ ] **Step 2: Spec §12 acceptance checklist**

Run each and record output:
```bash
cd motion
npm run check:brand                                            # -> check-brand: ok
node scripts/frame.mjs showreel-15s --at 7.5                   # -> path to PNG
ffprobe -v error -show_entries format=duration -of csv=p=0 videos/showreel-15s/out/showreel-15s.mp4  # ~15
git check-ignore videos/showreel-15s/out/showreel-15s.mp4      # -> ignored
```
Expected: all four succeed.

- [ ] **Step 3: Repo hygiene**

Run:
```bash
cd ..   # repo root
git status --short | grep -E "\.mp4|\.png" || echo "no binaries staged"
grep -n "motion/WORKFLOW.md" AGENTS.md
pre-commit run --all-files 2>/dev/null | tail -5 || true
```
Expected: no binaries staged; AGENTS.md row present; pre-commit passes (or only pre-existing failures unrelated to `motion/`).

- [ ] **Step 4: Confirm scope boundaries**

Run: `git diff --stat 20037a6 HEAD -- src/ dashboard/ .github/`
Expected: empty (no Python/Next/CI files touched across the whole feature; `20037a6` is the branch point).

- [ ] **Step 5: Commit the plan document**

```bash
git add docs/superpowers/plans/2026-09-30-motion-graphics-workflow.md
git commit -m "docs(motion): implementation plan"
```

---

## Self-Review

**1. Spec coverage** (spec section → task):

- §1 Intent/success criteria → Task 10 (first production), Task 8 (WORKFLOW sufficiency)
- §2 Approach A rationale → Architecture header; skills/tooling per Tasks 1, 9
- §3 Layout (`motion/`, gitignore, no CI impact) → Task 1, Task 12 Step 4
- §4 Brand layer (`brand.md`, `MOTION.md`, pre-populated brand-intake format) → Task 7
- §5 Skill layer (vendor pack, `.opencode/rules/motion.md`, AGENTS.md row) → Tasks 8, 9
- §6 Render pipeline (Chrome→PNG→FFmpeg, video.json, `--frames`, `--preview`, determinism contract) → Tasks 2, 3, 5
- §7 Preview & QA loop (Play/Replay, frame extraction, self-correct) → Tasks 3, 6, 10 Steps 8–9
- §8 First production (15s, real facts, silent, optional audio field) → Task 10 (+ audio mux in Task 2 `ffmpegArgs`)
- §9 Repo integration table → Tasks 1, 8, 9
- §10 Risks (fonts, sandbox, Ethiopic, seek purity, git bloat, invented stats) → Review Focus lines 1–5 + Task 7 Step 8 fact-check
- §11 Out of scope → enforced by Task 12 Step 4
- §12 Acceptance → Tasks 5, 10 Step 10, 11 (second production), 12 Step 2

**2. Placeholder scan:** no TBD/TODO; every code step carries full code; the only "discover" step is Task 4 Step 3 (fontsource filenames), which deliberately defers to the filesystem as ground truth with an explicit update-both-files instruction.

**3. Type consistency:** `loadConfig`/`frameCount`/`ffmpegArgs`/`assertConfigMatchesPage`/`ConfigError` used identically in Tasks 5–6–10; `launchBrowser`/`openVideoPage`/`seekTo`/`screenshotPNG` identical in Tasks 5–6–10; `renderVideo`/`captureFrame` signatures match their test call sites; `VideoConfig` fields (`outDir`, `outPath`, `durationSec`) match template contract.

**4. Review Focus → tests:** (1) Chrome launch → Task 3 launch-failure test + Task 5 integration; (2) seek purity → Task 3 determinism/statelessness + Task 10 determinism; (3) duration mismatch → Task 2 unit + Task 5 integration rejection; (4) fonts/tofu → Task 4 magic-bytes + Task 10 `document.fonts.check`; (5) FFmpeg corruption → Task 5 ffprobe assertions + exit-code check in `render.mjs`. All five covered.
