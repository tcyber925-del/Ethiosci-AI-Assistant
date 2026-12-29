---
name: pr-auto
description: One-shot PR auto-fix — apply CodeRabbit suggested diffs on the current branch's PR, resolve their threads, commit, push, trigger re-review, and verify. Use when asked to "apply review suggestions" or run /pr-auto.
---

# pr-auto

Ported from `.opencode/commands/pr-auto.md`. Full docs: `scripts/pr-auto-loop/README.md`.

Requires an authenticated `gh` CLI and `python3`, on a branch with an open PR.

**Merges:** the script finishes with `verify`, which squash-merges the PR when it has no
unresolved threads, no required approval, and an approved or empty review decision. Only run
it when the user is OK with that merge; for a status check use `pr-read`.

```bash
bash scripts/pr-auto-loop/pr-review-loop.sh auto [-n MAX_ITERATIONS] 2>&1 || echo "Script failed"
```

`-n` defaults to 3. Pass through any arguments the user gave.

Then summarize what was applied, what was skipped, and the terminal state:
`[success]` (0), `[pending]` (1), `[blocked]` (2), `[no-pr]` (3).
