# Motion graphics

Video production for EthioSci lives in `motion/`. Full pipeline:
`motion/WORKFLOW.md` (read it before producing or editing any video).

- Brand facts: `motion/brand.md` · Style rules: `motion/MOTION.md`
- Build: edit `motion/videos/<name>/index.html` (pure `seek(t)` contract)
- QA: `cd motion && npm test` + `node scripts/frame.mjs <name> --at <t>`
- Render: `cd motion && node scripts/render.mjs <name>` -> `out/<name>.mp4`
- Skills: `.agents/skills/` (motion-graphics pack: launch-video, vox-explainer,
  motion-effects, reel-export, ...)
