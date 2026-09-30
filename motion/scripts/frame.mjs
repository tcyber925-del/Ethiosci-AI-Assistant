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
import { loadConfig, resolveVideoDir, assertConfigMatchesPage, ConfigError } from './lib/config.mjs';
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
