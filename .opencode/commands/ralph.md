---
description: Run Ralph autonomous agent loop to implement PRD stories
---

Run the ralph agent loop to implement PRD stories from `scripts/ralph/prd.json`.
If that file is absent, stop and ask for the next feature PRD; do not reuse archived state.

!`./scripts/ralph/ralph.sh 5`

Then read `scripts/ralph/progress.txt` and `scripts/ralph/prd.json` and summarize:
1. Which stories were completed
2. Any failures or blockers
3. What the next story to tackle is (if any remain)
