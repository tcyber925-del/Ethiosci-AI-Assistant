# EthioSci Motion Graphics Production Workflow — Design Spec

**Date:** 2026-09-30
**Status:** Approved design (brainstorming phase); pending spec review → implementation plan
**Classification:** Architectural — new production capability added to the repo

## 1. Intent

A repeatable, in-repo pipeline where an AI agent writes deterministic animation code
(every frame a pure function of time), previews it in a browser, and renders
brand-accurate MP4 videos. Adapted from the code-based motion-graphics workflow
inspired by the Claude/Grok showreel posts (stephanlivera X thread), specialized for
EthioSci.

**Recurring outputs:** marketing/promo clips (15–30 s) and feature explainers.
**First production:** a 15 s EthioSci showreel that validates the pipeline end-to-end.

**Success criteria:**

- A future agent session can produce a new branded video by reading `motion/WORKFLOW.md` alone.
- Renders are deterministic: same source → byte-comparable frames, no wall-clock drift.
- Every frame is code (HTML/Canvas/SVG via a pure `seek(t)`), fully editable, no diffusion video models.
- All copy/numbers in videos come from explicit facts in `brand.md` — no invented claims.

## 2. Chosen approach

**Approach A — HTML/Canvas `seek(t)` + headless Chrome + FFmpeg**, using the
`charlie947/motion-graphics-skills` pack vendored into `.agents/skills/`.

Rationale (vs. alternatives considered):

- **Remotion subproject (B):** rejected for now — adds a heavy npm dependency tree,
  Chromium download, and a license consideration; overkill for 15–45 s clips. Revisit
  if productions become long/multi-scene React compositions.
- **Prompt-to-video SaaS (C):** rejected — no frame-accurate text/timing control,
  not editable, incompatible with a repeatable brand pipeline.

Environment prerequisites already satisfied: Node 24, FFmpeg 6.1, Google Chrome.

## 3. Repository layout

```
motion/
├── brand.md                 # brand facts: name, tagline, palette, fonts, copy rules
├── MOTION.md                # motion rules: easings, timing, banned defaults, scene grammar
├── WORKFLOW.md              # the pipeline doc: brief → build → preview → QA → render → variants
├── templates/
│   └── base/ index.html     # self-contained skeleton: seek(t), Play/Replay, scene scaffold
├── scripts/
│   ├── render.mjs           # headless Chrome: seek(t) per frame → PNG → ffmpeg → out.mp4
│   └── frame.mjs            # extract single frame(s) for QA stills / social posters
├── videos/
│   └── <name>/              # one production per folder: index.html, video.json, brief.md, out/
└── package.json             # scripts only ("npm run render <name>"); no runtime deps
```

**Git policy:** `index.html`, `video.json`, `brief.md` are committed (source of truth).
Rendered `out/*.mp4` and frame PNGs are gitignored (repo has a pre-commit large-file
guard).

**No changes to Python or Next.js code. Renders are local/manual — no CI impact.**

## 4. Brand layer

### `motion/brand.md`

Authored from live sources only:

- **Design tokens** from `dashboard/src/app/globals.css`: canvas `#FAFAFA`, accent
  teal `#14B8A6` (hover `#0D9488`), focus `#0EA5E9`, error `#EF4444`, text inks;
  fonts Inter (sans), Spectral (serif display), Anton (poster display), JetBrains Mono
  (code), Noto Sans Ethiopic (Amharic).
- **Copy facts** from the landing page (`dashboard/src/app/(marketing)/page.tsx`):
  EthioSci, science learning for Ethiopian Grades 7–12; biology, chemistry, physics,
  mathematics; Amharic + English; free for learners; Telegram `@ethiobio_bot`;
  answers grounded in national curriculum textbooks with citations; lesson-plan
  copilot + adaptive quizzing for teachers/students; `https://ethiosci.app`.
- **Naming rule:** brand is `EthioSci`; legacy `ethiobio_*` identifiers (bot handle,
  GHCR image, etc.) appear only where factually required (e.g. `@ethiobio_bot`).

Every fact explicit so the agent never invents claims, stats, or testimonials.

### `motion/MOTION.md`

Format compatible with the `brand-intake` skill output so every charlie947 skill reads
it first. Contents:

- **Palettes:** primary light (`#FAFAFA` + `#14B8A6`) and a documented dark/ink video
  variant (near-black canvas + teal), since motion reads better on dark — light remains
  canonical for brand surfaces.
- **Type scale & roles:** Anton for kinetic display type, Inter for UI/body,
  Spectral for editorial pull-quotes, Noto Sans Ethiopic for all Amharic.
- **Easing set:** named curves (e.g. `easeOutExpo ≈ cubic-bezier(.22,1,.36,1)`,
  `easeInOutCubic`) — skills reference these by name.
- **Timing:** "motion on twos" default (15 fps stepping at 30 fps output), scene beat
  guidance for 15–30 s durations.
- **Banned defaults:** generic glow, typewriter effect, lorem ipsum, stock gradients,
  invented statistics, letter-splitting Ethiopic text (Amharic animates whole-word).
- **Amharic rule:** Ethiopic renders in Noto Sans Ethiopic; verify glyph coverage in a
  QA frame whenever Amharic appears.

### Pre-population note

`brand-intake` would normally generate these files interactively. We pre-populate them
from the sources above; the skill remains installed for future re-runs/updates.

## 5. Skill layer

- Install `charlie947/motion-graphics-skills` into `.agents/skills/` (project-local, where
  other vendored skills live) via `npx skills add charlie947/motion-graphics-skills`,
  keeping MIT attribution.
- Primary skills used: `motion-brief-writer`, `launch-video`, `vox-explainer`,
  `motion-effects`, `animated-chart`, `reel-export`. `brand-intake` satisfied by §4.
- Add `.opencode/rules/motion.md` (short: where the workflow lives, how to run a render)
  plus one row in the AGENTS.md Module Index pointing at `motion/WORKFLOW.md`. This is
  the hook that makes the workflow discoverable in future sessions.
- If `npx skills add` targets a global location instead of the repo, fall back to
  vendoring the `skills/` folder manually into `.agents/skills/` (preserve LICENSE).

## 6. Render pipeline

### `motion/scripts/render.mjs`

- Loads `motion/videos/<name>/index.html` in headless Chrome (`--headless=new`), using
  the installed Google Chrome; auto-detect fallback to any available Chromium.
- For each frame `i` in `0..totalFrames-1`: evaluate `window.seek(i / fps)` in the page,
  screenshot the fixed-size stage → PNG (streamed to FFmpeg stdin, not written to disk).
- Encode with FFmpeg: `-framerate <fps> -c:v libx264 -pix_fmt yuv420p -crf 18` →
  `videos/<name>/out/<name>.mp4`. yuv420p for wide player compatibility.
- Per-production config in `videos/<name>/video.json`:
  `{ width, height, fps, durationSec, audio?: "path" }` — defaults 1920×1080, 30 fps.
- CLI flags: `--frames 0,30,90` (QA stills only), `--preview` (skip encode).

### `motion/scripts/frame.mjs`

- Extracts a single frame (or a small set) at time `t` to PNG for QA scoring, stills,
  or social poster frames.

**Determinism contract:** `seek(t)` must be a pure function of `t` — no
`requestAnimationFrame`, no `Date.now()`, no randomness without a seeded PRNG. The base
template documents this contract; QA flags violations.

## 7. Preview & iteration loop

1. Agent writes/edits `motion/videos/<name>/index.html` from `templates/base/` + a brief.
2. Preview: open the file in the browser Review pane — Play/Replay buttons drive
   `seek(t)` locally (no server required).
3. Human gives plain-English notes ("slow the morph in scene 3", "swap text to …",
   "use these hex codes") → agent edits code → re-preview.
4. **QA pass:** extract mid-scene frames with `frame.mjs`, score composition,
   typography, color, and fact accuracy against `MOTION.md`/`brand.md`, self-correct,
   repeat once.

## 8. First production: `motion/videos/showreel-15s/`

15 s, 1920×1080 @ 30 fps EthioSci showreel:

- Kinetic type of real value props (four subjects, Grades 7–12, Amharic + English).
- Geometric morph beats across subject themes.
- A stats beat using only landing-page facts (no invented numbers).
- Ends on EthioSci branding + `ethiosci.app`.
- Audio: **silent for v1** (no audio track rendered). `video.json` keeps an optional
  `audio` field so a later production can mux a file without pipeline changes.

This production proves brief → preview → QA → render end-to-end and seeds
`WORKFLOW.md` with a worked example.

## 9. Repo integration

| Change | Purpose |
|---|---|
| `motion/` directory tree (§3) | The capability itself |
| `.agents/skills/` += motion-graphics skills | Agent knowledge for each production stage |
| `.opencode/rules/motion.md` + AGENTS.md Module Index row | Session discoverability |
| `.gitignore` += `motion/videos/*/out/` | Keep rendered binaries out of git |

No changes to `src/`, `dashboard/`, CI workflows, or deployment.

## 10. Risks & mitigations

| Risk | Mitigation |
|---|---|
| CDN font fetch makes headless renders nondeterministic/offline-broken | Bundle font files locally in `templates/base/` (system-font fallback stack documented) |
| Chrome sandbox failure in headless env | `--no-sandbox`/`--disable-dev-shm-usage` flags guarded behind detect-and-retry |
| Amharic glyphs missing in render | Noto Sans Ethiopic bundled; QA frame required whenever Ethiopic text appears |
| `seek(t)` not pure (drift, wall-clock) | Contract documented in template; QA step flags violations |
| Video files bloating git | `out/` gitignored; pre-commit large-file guard already present |
| Agent invents stats/claims | `brand.md` is the single fact source; QA checks copy against it |

## 11. Out of scope

- Remotion / AE / diffusion-video tooling (revisit if needs outgrow Approach A).
- CI-automated renders, hosting/serving videos from the app.
- AI-generated B-roll (photoreal faces/organic imagery still need image/video models).
- Music licensing/SFX production beyond optional code-synthesized audio.

## 12. Testing / acceptance

- `node motion/scripts/render.mjs showreel-15s` produces `out/showreel-15s.mp4`
  (duration ≈ 15 s, 1920×1080, h264/yuv420p) on a clean checkout.
- `node motion/scripts/frame.mjs showreel-15s --at 7.5` writes a QA still.
- `--frames` preview mode works without FFmpeg installed.
- QA frames show correct brand colors/type and no invented facts.
- A second production (one feature explainer) can be created using only
  `WORKFLOW.md` + skills — validates the workflow doc is sufficient.
