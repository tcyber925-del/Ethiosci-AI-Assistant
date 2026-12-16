# explainer-adaptive-quizzes — EthioSci 10s feature explainer

**Audience:** prospective learners and teachers (landing page, social, in-product).
**Format:** 1920×1080, 30 fps, 10 s, silent. Dark variant (`#0C0F0E` canvas).
**Voice:** direct, factual — every word verbatim from `brand.md`.
**Scope:** this production promotes ONE feature only — adaptive quizzing.

## Scene board

| # | Time | Visual | Copy (verbatim from brand.md) |
|---|---|---|---|
| 1 | 0.0–2.0s | Title card: display type assembles on `easeOutExpo`, teal underline sweeps | `Adaptive quizzing` |
| 2 | 2.0–4.5s | Question card with three ascending difficulty bars stepping up beat by beat (geometric morph, `easeInOutCubic`) | `difficulty adapts to the student's answers` |
| 3 | 4.5–6.5s | Explanation panel reveals beneath the card (`easeOutExpo`) | `an explanation after every question` |
| 4 | 6.5–10.0s | End card assembles by 8.5s and holds ≥1.5s (MOTION.md hold rule) | `Free for learners` / `ethiosci.app` |

## Constraints

- Palette only: `#0C0F0E`, `#FAFAFA`, `#14B8A6` (+ `#0D9488` if needed).
- Motion on twos; scene beats 2–4 s; final branding card holds ≥ 1.5 s.
- No banned defaults (MOTION.md): no glow, typewriter, gradients, stats.
- Deterministic `seek(t)`; onTwos quantization at the top of `seek`.
- Whole-word animation only — never letter-split.
- No Ethiopic text in this production (Latin faces only; fonts still local).
