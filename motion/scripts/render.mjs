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
  loadConfig, resolveVideoDir, frameCount, ffmpegArgs, assertConfigMatchesPage, ConfigError,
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
    // Deviation from plan (report: task-5 round 1): dieErr() results must carry
    // isFfmpegDeath too — the drain-race throw (line ~98) beats stdin's EPIPE
    // 'error' event, and without the flag line 115 throws the generic
    // "exited during encode" message instead of the exit-code message the
    // mid-encode-death test expects ("ffmpeg exited 3 … simulated failure").
    const dieErr = () => {
      const err = new Error(
        ffSpawnErr
          ? `ffmpeg not found: ${ffSpawnErr.message}`
          : `ffmpeg exited during encode:\n${ffErr.slice(-2000)}`,
      );
      err.isFfmpegDeath = true;
      return err;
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
