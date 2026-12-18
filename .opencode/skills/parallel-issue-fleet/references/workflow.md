# End-to-end checklist

Run from the skill directory: `.opencode/skills/parallel-issue-fleet/`.
Every command prints JSON; read it rather than the exit code alone.

## 0. Preflight

- [ ] `git -C <repo> status --porcelain` is empty (base checkout clean).
- [ ] `git -C <repo> log -1 --oneline` exists on the base branch.
- [ ] `gh auth status` works if you will review pull requests.
- [ ] Issues have distinct file scopes.
- [ ] `AGENTS.md` and repository instructions are read.

## 1. Plan and gate

- [ ] Build the dependency graph; group overlapping issues into waves.
- [ ] For each issue: save the body and labels, then run `readiness`.
- [ ] Keep the `criteria` array and note the `source` (`triage`, `written`, or
      `label`). Do not dispatch when `ready` is false.
- [ ] Get the human's approval for the plan.

## 2. Dispatch (one per issue)

- [ ] `brief --repo <owner/name> --issue <n> --slug <slug> --base <base>`
- [ ] Make the printed `subagent` call with your own tool.
- [ ] `record --repo <owner/name> --issue <n> --session <returned id>`
- [ ] On a failed call: `launch-failed --repo <owner/name> --issue <n> --reason "<error>"`

Repeat until the wave is dispatched or the cap of 3 is reached. Do not dispatch
a duplicate issue or branch; the script refuses both.

## 3. Verify isolation

- [ ] `status` shows one live worker per issue, each with its own worktree.
- [ ] `verify-isolation` exits 0.
- [ ] `base_repo_leaks` is empty; `untouched_worktrees` is empty (or explained).
- [ ] Every worker's worktree is on `issue/<n>-<slug>`.

## 4. Review as workers report back

- [ ] Wait for each `<background-result>`; never poll.
- [ ] `update --session <id> --status <reported> [--status-detail <detail>] [--pr <url>]`
- [ ] `gate --session <id>` and confirm exit 0; `update --status finished` is refused otherwise.
- [ ] `diff --session <id>` and review against the issue's criteria.
- [ ] `qa --session <id>`, dispatch the printed reviewer call, and compare its verdict
      with your own.
- [ ] Compare the gate with the worker's report; state which readiness source
      the review used.
- [ ] Send findings with `followup --session <id> --message "..."`, then make
      the printed `subagent` call. Do not dispatch a replacement worker.

## 5. Integrate

- [ ] One PR at a time, in dependency order.
- [ ] Re-run the gate after each merge.
- [ ] Merge is a human action; never merge for them.

## 6. Clean up

- [ ] `close --session <id>` and make the printed cleanup call.
- [ ] `close --session <id> --confirmed` to remove the worktree and free the slot.
- [ ] Delete `issue/<n>-*` branches for merged or abandoned PRs.
