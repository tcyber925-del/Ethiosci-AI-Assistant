# Continuation, verification, and recovery protocol

This protocol extends the existing fleet; it does not create a second orchestrator. Use the existing ledger, worker sessions, Git worktrees, GitHub Issues/PRs, repository checks, CI, and deployment hooks.

## 1. Re-enter the workflow on every continuation

Use this protocol whenever a conversation resumes, a worker reports back, CI changes state, a PR receives feedback, or a deployment/health check fails.

1. Read `SKILL.md` and the applicable repository instructions.
2. Run `python3 scripts/opencode_fleet.py status` and inspect the ledger.
3. Reconcile each recorded worker with observable evidence: session result, worktree path and branch, current HEAD, changed files, PR URL/state, and checks.
4. Identify the last verified checkpoint and the next incomplete checkpoint. Continue from there; do not assume the previous turn completed an action just because it discussed it.
5. Reuse the existing issue, worker session, branch, and PR when they still represent the same task. Do not dispatch a duplicate worker or open a duplicate issue simply because context was lost.
6. If evidence conflicts with the ledger, prefer fresh observable evidence, explain the discrepancy, and update the ledger with the existing commands where possible. Do not silently overwrite unexplained state.

The skill's description helps OpenCode select it, but routing is not a guarantee. When the current task is clearly an in-progress fleet workflow, explicitly re-read and follow this skill rather than assuming it was loaded earlier.

## 2. Use explicit verification outcomes

For each gate, PR review, CI result, and post-deploy check, record one of these outcomes in the coordinator's report:

- **PASS** — the required check completed successfully against the exact commit being evaluated, with usable evidence.
- **FAIL** — the check completed and found a failure.
- **BLOCKED** — the check could not run because a prerequisite or approval is missing.
- **INCONCLUSIVE** — evidence is missing, stale, contradictory, timed out, skipped, or cannot be tied to the commit/version under evaluation.

Only PASS satisfies a required gate. A worker's claim, a green result for an earlier SHA, a skipped check, or a successful deployment command alone is not PASS.

For code verification:
1. Record the worker/PR head SHA.
2. Run `gate --session <id>` and inspect its JSON output and exit code.
3. Confirm the gate tested that same head SHA. If the head changes, rerun the gate.
4. Review `diff --session <id>` against the issue acceptance criteria.
5. Run `qa --session <id>` and obtain independent review.
6. Inspect GitHub required checks and review feedback on the current PR head. Resolve or explicitly report each blocker.

The existing gate records results in the ledger. Do not claim that it enforces CI status or post-deploy health if those checks were not actually queried.

## 3. Recover failures without creating a new control plane

When a worker, gate, CI run, or deployment check fails:

1. Capture the failing step, relevant command/result, timestamp, commit SHA or deployed version, and a short sanitized error summary. Never copy tokens, credentials, private environment values, or secret-bearing logs into issues or Telegram.
2. Classify the failure:
   - transient infrastructure/network/rate-limit failure;
   - code/test/acceptance failure;
   - missing prerequisite or human decision;
   - unsafe/ambiguous state.
3. Retry a clearly transient, read-only check once, unless repository policy or the service's retry guidance requires a safer approach. Do not repeatedly retry deterministic test failures or repeat side effects.
4. If it still fails, inspect existing open issues and PRs for the same underlying problem. Update the relevant issue with evidence and next action; create a new issue only for a distinct actionable failure. Do not create duplicate issues for repeated events from the same root cause.
5. If the issue is safe and ready for agent work, use the existing readiness gate, dependency planning, worker cap, worktree isolation, and worker workflow. Never bypass acceptance criteria or isolation checks to recover faster.
6. If the failure is blocked, ambiguous, repeated, security-sensitive, or requires production mutation, stop automated recovery and escalate to the human with evidence and options.
7. After a fix, rerun the relevant check against the new commit. A previous failure is not cleared by a worker saying it was fixed.

A retry is bounded recovery, not an infinite loop. Do not create a replacement worker for an existing issue while its original worker may still be active.

## 4. PR, review, and merge boundary

- A worker returning, creating a branch, or opening a PR does not mean the task is complete.
- Verify the PR points to the expected issue/branch and inspect the actual diff.
- Require a passing repository gate and current required CI checks; rerun the gate when the head SHA changes.
- Obtain independent QA and address blocking review findings.
- Report the exact head SHA and evidence to the human.
- **Never merge the PR.** Human approval and merge remain outside the worker's authority.
- After a human merge, verify the merge commit and follow the repository's existing deployment workflow. Do not invent a parallel deployment mechanism.

## 5. Post-deployment check using existing hooks

After an existing deployment workflow reports success:

1. Identify the expected merge/deployment commit.
2. Use the existing service health/readiness endpoint or documented smoke check; make a read-only request.
3. Where available, query the service's version/build endpoint or deployment metadata and compare it with the expected commit. If the service does not expose a version, report that limitation. An unknown or mismatched deployed SHA is INCONCLUSIVE or FAIL, not PASS.
4. If the first health probe fails for a plausibly transient reason, wait briefly and retry that read-only probe once.
5. If the service remains unhealthy, record the sanitized evidence and find an existing issue for the same incident. Update/reuse it, or create one if this is a distinct actionable incident. Route it through the same issue-readiness and worker process.
6. Do not automatically roll back, alter production configuration, re-run a deployment with side effects, or change traffic without explicit human authorization and the repository's documented procedure.
7. Report separately: deployment job outcome, application health outcome, deployed-version outcome, and any unresolved uncertainty.

If no health endpoint, smoke test, version endpoint, or deployment metadata is available, do not invent one or claim post-deploy verification succeeded. Report the missing observability as a blocker and propose the smallest repository-specific follow-up.

## 6. Completion report

For each issue/PR, report:

- issue and PR links;
- worker/session and branch;
- verified commit SHA;
- repository gate result and evidence;
- independent QA result;
- current GitHub CI/review status;
- merge status (human-controlled);
- deployment job result, health result, and deployed version when applicable;
- any retry, issue reused/created, unresolved blocker, or human decision required.

Keep the report concise. Separate observed facts from assumptions and never label an unverified step complete.
