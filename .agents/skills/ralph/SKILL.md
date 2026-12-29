---
name: ralph
description: Ralph PRD loop — implement the highest-priority unfinished user story from scripts/ralph/prd.json, run quality checks, commit, mark it passing, and log progress. Use when asked to "run ralph", work through the PRD, or run /ralph.
---

# ralph

Ported from `.opencode/commands/ralph.md`. The agent prompt is `scripts/ralph/RALPH.md`;
its files are `scripts/ralph/prd.json` and `scripts/ralph/progress.txt`.

## Running it

- **If the `opencode` CLI is installed:** `./scripts/ralph/ralph.sh 5` (runs up to 5 iterations;
  the script only supports `--tool opencode`).
- **Otherwise (e.g. Devin):** do one iteration yourself by following `scripts/ralph/RALPH.md`:
  1. Read `scripts/ralph/prd.json` and the `## Codebase Patterns` section at the top of
     `scripts/ralph/progress.txt` (and the root `progress.txt`).
  2. Check out the PRD `branchName` (create it from `main` if missing).
  3. Pick the highest-priority story with `passes: false` and implement only that story.
  4. Run the quality checks below; fix until green.
  5. Set `passes: true` for that story in `prd.json`.
  6. Append a progress entry (what, files changed, learnings) to `scripts/ralph/progress.txt` —
     never overwrite it. Add general, reusable patterns to `## Codebase Patterns` and to the
     nearest `AGENTS.md`.
  7. Commit everything, including `prd.json` and `progress.txt`, as
     `feat: [Story ID] - [Story Title]`.

Ignore the "Obsidian PARA vault / `1-Projects/...`" path note in `RALPH.md`: in this repo the
code is at the repository root.

## Quality checks

```bash
ruff check .
mypy src/
(cd dashboard && npx tsc --noEmit)
pytest tests/ -v -k "not slow"
```

Frontend stories are not done until the changed page is verified in a browser.

## Report

Summarize which stories were completed, any failures or blockers, and the next story.
When every story has `passes: true`, say so (the loop's stop marker is `<promise>COMPLETE</promise>`).
