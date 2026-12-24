# End-to-end workflow reference

Use this checklist with `SKILL.md` and `references/prompts.md`. `SKILL.md` explains why each step
exists; this file is the order and the hand-off points. Run the commands below from the skill
directory (`.agents/skills/parallel-issue-fleet/`); `python3 scripts/fleet.py` is the canonical
form.

On Devin, follow `references/devin.md` with `scripts/devin_fleet.py` instead; the approval gate,
review, and integration rules below still apply.

## 0. Preflight

- `OPENHANDS_API_KEY` is set in the coordinator.
- `python3 scripts/fleet.py dispatch --repo <owner/name> --issue <n> --slug <slug> --dry-run`
  for the first issue; confirm quota.
- For every issue, run the readiness gate and record the source:

  ```bash
  mkdir -p .fleet
  gh api "repos/<owner>/<repo>/issues/<n>" -q .body > ".fleet/issue-<n>.md"
  python3 scripts/fleet.py readiness --body ".fleet/issue-<n>.md"
  ```

  Exit 0 is dispatchable. `source: "triage"` is an independent check; `source: "written"` is
  not, because the worker read the same text. A `ready: false` result is the only readiness hard
  stop.
- Build the dependency graph and waves. Parallelise only file-disjoint, dependency-free issues.
- **The human approves the plan and waves before any dispatch.** Readiness is not approval;
  present the graph, waves, and issue list and wait for explicit sign-off.
- `dispatch` records each worker in `.fleet/ledger.json`; keep the dependency graph and waves in
  your plan.

## 1. Dispatch one worker per issue

- `python3 scripts/fleet.py dispatch --repo <owner/name> --issue <n> --slug <slug> --base <base>`.
- Own sandbox is the default. Confirm every own-sandbox worker's `sandbox_id` is distinct from
  every other live worker.
- When quota is exhausted, `dispatch` switches to `--fallback` automatically: it picks the first
  RUNNING sandbox, which may be an own-sandbox worker's. A new sandbox cannot be reserved while
  quota is exhausted, so list candidates with `fleet.py sandboxes --status PAUSED`, pick one that
  `fleet.py status` shows is not referenced by any live worker, and pin it with
  `--sandbox-id <id>` (resume is quota-free); reuse that one sandbox for the whole fallback
  group, or wait for the daily reset. If an automatic fallback collides with a running
  own-sandbox worker, remove its worktree via agent bash while the sandbox is alive, then delete
  that fallback conversation (`delete --conv <id>`) only after verifying it does not tear down
  the sandbox, and re-dispatch pinned to the reserved sandbox. Otherwise the step 2 check
  refuses the fleet. Fallback creates one worktree per worker. Pass `--fallback` to force it.
  The brief requires `cd <worktree>` first, but `cd` is an instruction, not enforcement.
- Keep the fleet at four provisioned workers unless `--max-workers` says otherwise.
- The worker brief carries the issue number, the branch, the base, the repository rules
  (`AGENTS.md`), a generic verification instruction (run the relevant commands), the non-draft
  PR requirement, and the no-merge/no-force-push constraints. The acceptance criteria live in
  the issue body the worker is told to read; `dispatch` has no separate criteria argument.

## 2. Verify isolation

- `python3 scripts/fleet.py status`; the raw `sandbox_collisions` field also reports the expected
  shared-sandbox groups and deleted rows. Read the `workers` list and refuse if a live own-sandbox
  worker shares its `sandbox_id` with any other live worker, where "live" means the ledger entry
  is not `deleted`; a completed but undeleted worker still holds its sandbox id. A group made
  only of shared-sandbox workers is expected; rely on `verify-isolation` below.
- For shared-sandbox workers, `python3 scripts/fleet.py verify-isolation` is only trustworthy
  with a single shared sandbox (exit 11 means a base repo was modified). With more than one
  shared sandbox (for example, workers pinned to different `--sandbox-id` values), the no-arg
  form checks other sandboxes' worktrees inside the first one and can report spurious rows; run
  it once per shared-sandbox worker with `--conv <id>` instead.
- Never enter a worker's sandbox to review it.

## 3. Review

- `python3 scripts/fleet.py diff --conv <id>` for the whole changeset, `--path` for one file. A
  `degraded: true` result means file contents are unavailable; read the patch from the PR.
- Review against the issue's acceptance criteria. If `readiness.source == "written"`, say in
  the report that the criteria were not independently established.
- Run the repository's full gate yourself against the worker's head, not your base checkout.
  Create (or reuse) a review worktree at `/workspace/fleet-review-<n>` (not `/tmp`, which
  resets): `git worktree add /workspace/fleet-review-<n>`, run `gh pr checkout <n>` from inside
  it, `npm ci`, then typecheck, lint, test, build. On a re-review, fetch in the worktree
  (`git -C /workspace/fleet-review-<n> fetch`) and `gh pr checkout <n>` again; `git worktree
  remove` it when done. Do not rely on the worker's report alone. For UI or browser work, run
  the repo's one-time `npm run setup:browsers` first, then its E2E target.
- Check CI and the advisory `review` check. A green `opencode-review` run does not by itself
  prove a review was posted; look for a bot comment newer than the head, or the `review`
  check result.

## 4. Rerun a fix in the same worker sandbox

- Send corrections with `python3 scripts/fleet.py followup --conv <id> --message "<finding>"`.
- Reuse the same conversation and sandbox. Do not create a replacement worker and do not edit
  the worker's branch yourself.
- Keep the message non-empty. A message read from a file under `/tmp` can be lost across a
  container reset, and `send-message` still returns success. Pass the text inline and assert
  its length before sending.
- After sending, confirm `execution_status: running`. If it is `finished` immediately, check the
  `followup` response (`execution_status`, `response`); an empty message makes the agent repeat
  its final response.
- Re-review the new head and rerun the gate.

## 5. Integrate

- Merge is a human action; the coordinator must not merge. The human merges one PR at a time, in
  dependency order; re-run the gate after each merge.
- Unblock the next wave only after the dependency is merged.

## 6. Clean up after merge

- Own-sandbox worker: `python3 scripts/fleet.py delete --conv <id>` removes the conversation and
  its sandbox. Cloud has no per-conversation worktree.
- Shared-sandbox worker: the worktree lives in the shared sandbox, and `delete --conv <id>` was
  observed to remove only the conversation (unverified for the fallback era; if it tears down
  the sandbox, it destroys the other workers' worktrees). Remove the worktree first via agent
  bash while the sandbox is alive, then delete the conversation only after verifying, or leave
  it until the sandbox is otherwise unused. If the sandbox is `PAUSED`, resume it first
  (`POST /api/v1/sandboxes/{id}/resume`), then re-read it with
  `GET /api/v1/sandboxes?id=<sandbox_id>` for its current `AGENT_SERVER` URL and
  `session_api_key`. Then remove the worktree with
  `POST {agent_server_url}/api/bash/execute_bash_command` (header `X-Session-API-Key`, body
  `{"command": "git -C <base_repo> worktree remove <path> && git -C <base_repo> worktree prune"}`).
  `agent_bash` sets no working directory, so `git -C <base_repo>` is required; `--force` is
  usually required after build/tests leave untracked artifacts, and it discards unmerged local
  edits. `fleet.py` has no cleanup subcommand. Do not delete a sandbox another worker still
  uses.
- Delete the remote `issue/<n>-*` branch once the PR is merged or abandoned.
- `python3 scripts/fleet.py delete --all` removes every entry with a `conversation_id` from the
  ledger, even if its `DELETE` call failed (a failed delete can orphan an untracked sandbox);
  entries without a `conversation_id` survive. Remove shared worktrees before `delete --all`: it
  drops the `sandbox_id`, `worktree_path`, and `base_repo` those cleanups need. It does not
  delete remote branches.
- Free slots only after the diff has been reviewed and the worker is no longer needed.

## Rules

- Never merge. Never force-push. Never give two workers the same branch.
- Never review by entering a worker's sandbox.
- Never dispatch an issue with no acceptance criteria and no triage block.
- Never rely on conversation memory for worker state; use the ledger.
