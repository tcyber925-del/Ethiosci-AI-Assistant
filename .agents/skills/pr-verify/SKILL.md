---
name: pr-verify
description: Check whether the current PR is approved, has unresolved threads, or can be merged. Use when asked "is the PR ready to merge" or run /pr-verify.
---

# pr-verify

Ported from `.opencode/commands/pr-verify.md`. Full docs: `scripts/pr-auto-loop/README.md`.

**This command can merge.** When the PR has no unresolved threads, no required approval, and an
approved or empty review decision, `verify` squash-merges it. Run it only when the user has asked
to merge; to answer "is it ready?" without merging, use `pr-read`.

```bash
bash scripts/pr-auto-loop/pr-review-loop.sh verify 2>&1 || echo "Script failed"
```

Report the terminal state — `[success]` (0), `[pending]` (1), `[blocked]` (2),
`[no-pr]` (3) — and suggest the next action.
