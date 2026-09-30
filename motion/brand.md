# EthioSci — Brand Facts for Motion Graphics

Single source of truth for every word and number that appears in a video.
If a fact is not here, do not put it on screen. **No invented numbers,
stats, testimonials, or promises.**

## Identity

- **Product name:** EthioSci (never "EthioBio" — that rename is complete)
- **Tagline (display form, use in video/scene copy):** Science learning for
  Ethiopian Grades 7–12
  - Metadata title-case variant also exists: `Science Learning for Ethiopian
    Grades 7–12` (live only as the page/document title). Use sentence case
    everywhere else.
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

## Colors (from `dashboard/src/app/globals.css`, except ink — see below)

| Token | Hex | Use | Source |
|---|---|---|---|
| paper | `#FAFAFA` | light canvas, light text on ink | `globals.css` |
| teal | `#14B8A6` | primary accent, highlights, wordmark | `globals.css` |
| teal-dark | `#0D9488` | hover / pressed / secondary accent | `globals.css` |
| ink | `#0C0F0E` | dark video canvas, text on paper | motion design spec — `motion/templates/base/index.html` (intentionally not in `globals.css`: motion reads better on dark, spec mandates this variant) |
| focus | `#0284C7` | focus rings only (sparingly) | `globals.css` `--v2-focus` |
| error | `#DC2626` | error states only — never decoration | `globals.css` `--v2-error` |

Footnotes:

- **focus:** the previously documented `#0EA5E9` failed WCAG contrast
  (2.66:1) and was replaced by `#0284C7` (the live `--v2-focus`).
- **error:** the previously documented `#EF4444` was replaced by the live
  `--v2-error` value `#DC2626`.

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
