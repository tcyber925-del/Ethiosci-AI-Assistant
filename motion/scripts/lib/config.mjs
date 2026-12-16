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
