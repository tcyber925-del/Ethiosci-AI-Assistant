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
