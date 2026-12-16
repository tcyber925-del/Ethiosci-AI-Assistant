# Archived Ralph state (2026-12-16)

This directory preserves the Ralph state that was present before the loop was
paused. Nothing here is active.

| Archived file | Original path | Why archived |
|---|---|---|
| `prd.planner-agent.json` | `scripts/ralph/prd.json` | PA-001 through PA-005 were all `passes: false`, but the planner is implemented. A run would have redone completed work. |
| `prd.exam-readiness-v2.json` | `scripts/ralph/prd_v2.json` | All stories were already `passes: true`; it was not the file `ralph.sh` reads. |
| `last-branch.txt` | `scripts/ralph/.last-branch` | It said `ralph/interactive-diagramming`, which did not match the planner PRD in `prd.json`. |
| `progress.txt` | `scripts/ralph/progress.txt` | Execution log for the stale run; it contained only the initial header. |

`scripts/ralph/ralph.sh` requires an active `scripts/ralph/prd.json`. That file is
intentionally absent until a new feature PRD is chosen and reviewed. Do not
reconstruct it from this archive without checking the current code first.

Historical task PRDs remain in `scripts/ralph/tasks/` for reference.
