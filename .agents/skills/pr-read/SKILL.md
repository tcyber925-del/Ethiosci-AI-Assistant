---
name: pr-read
description: Show the current branch's PR review status, review decision, and unresolved threads, then suggest the next action. Use when asked "what's the PR status" or run /pr-read.
---

# pr-read

Ported from `.opencode/commands/pr-read.md`. Full docs: `scripts/pr-auto-loop/README.md`.

```bash
bash scripts/pr-auto-loop/pr-review-loop.sh read 2>&1 || echo "No PR or script failed"
```

Then summarize the current state and suggest the next action
(usually `pr-auto`, `pr-push`, or `pr-goal`).
