---
name: pr-goal
description: Run the PR review goal loop until the PR is merged or blocked — polls on an interval, auto-applies CodeRabbit diffs, pushes, resolves threads, triggers re-review, and stops on merge or stagnation. Use when asked to "drive this PR to merge" or run /pr-goal.
---

# pr-goal

Ported from `.opencode/commands/pr-goal.md`. Full docs: `scripts/pr-auto-loop/README.md`.

Requires an authenticated `gh` CLI and `python3`, on a branch with an open PR. Despite the README,
the script exits `[no-pr]` on a branch without one, so create it first (`gh pr create --fill`).

**Merges:** the script finishes with `verify`, which squash-merges the PR when it has no
unresolved threads, no required approval, and an approved or empty review decision. Only run
it when the user is OK with that merge; for a status check use `pr-read`.

```bash
bash scripts/pr-auto-loop/pr-review-loop.sh goal [--every 5m] [--stagnation 5] 2>&1 || echo "Script failed"
```

This is long-running; run it in a background shell and poll its output.

Then summarize the current state, how many cycles ran, and the terminal state:
`[success]` (0), `[pending]` (1), `[blocked]` (2), `[no-pr]` (3).
