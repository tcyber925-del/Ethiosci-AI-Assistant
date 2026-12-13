---
name: pr-goal
description: Run the PR review goal loop until the PR is merged or blocked — polls on an interval, auto-applies CodeRabbit diffs, pushes, resolves threads, triggers re-review, and stops on merge or stagnation. Use when asked to "drive this PR to merge" or run /pr-goal.
---

# pr-goal

Ported from `.opencode/commands/pr-goal.md`. Full docs: `scripts/pr-auto-loop/README.md`.

Requires an authenticated `gh` CLI and `python3`. Creates the PR if the branch has none.

```bash
bash scripts/pr-auto-loop/pr-review-loop.sh goal [--every 5m] [--stagnation 5] 2>&1 || echo "Script failed"
```

This is long-running; run it in a background shell and poll its output.

Then summarize the current state, how many cycles ran, and the terminal state:
`[success]` (0), `[pending]` (1), `[blocked]` (2), `[no-pr]` (3).
