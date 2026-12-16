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
