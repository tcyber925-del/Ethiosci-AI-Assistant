---
name: pr-push
description: Commit uncommitted changes, push to the PR branch, auto-resolve review threads on touched files, then verify. Use when asked to push review fixes or run /pr-push "message".
---

# pr-push

Ported from `.opencode/commands/pr-push.md`. Full docs: `scripts/pr-auto-loop/README.md`.

Requires an authenticated `gh` CLI and `python3`.

**Merges:** the script finishes with `verify`, which squash-merges the PR when it has no
unresolved threads, no required approval, and an approved or empty review decision. Only run
it when the user is OK with that merge; for a status check use `pr-read`.

```bash
bash scripts/pr-auto-loop/pr-review-loop.sh push "<commit message>" 2>&1 || echo "Script failed"
```

Use a conventional-commit message (`fix(scope): ...`), matching the repo history.

Then summarize what was pushed and the terminal state:
`[success]` (0), `[pending]` (1), `[blocked]` (2), `[no-pr]` (3).
