# EthioSci Motion Graphics — Workflow

Produce a brand-accurate video in one agent session. Every frame is code:
a pure `seek(t)` function rendered by headless Chrome → FFmpeg.

Read `brand.md` (facts) and `MOTION.md` (style) before writing any frame.

## Prerequisites

Node 24+, FFmpeg, Chrome or Chromium, and the motion skills:

```bash
npx skills add charlie947/motion-graphics-skills   # refresh source; vendored copy lives in agent/skills/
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

Verify: `ffprobe -v error -show_entries format=duration -of csv=p=0 videos/<name>/out/<name>.mp4`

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
- Skills live in `agent/skills/`: `motion-brief-writer`, `launch-video`,
  `vox-explainer`, `motion-effects`, `animated-chart`, `reel-export`,
  `brand-intake`.

## Worked example

`motion/videos/showreel-15s/` — 15s 1920×1080 showreel built by this pipeline.
