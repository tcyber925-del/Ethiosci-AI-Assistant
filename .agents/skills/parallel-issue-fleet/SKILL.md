---
name: parallel-issue-fleet
description: This skill should be used when the user asks to "run multiple agents in parallel", "spin up workers for several issues", "orchestrate a coordinator and workers", "dispatch one conversation per issue", "run issues in parallel in OpenHands Cloud", "run issues in parallel in Devin", "fan out GitHub issues to agents", "fan out Linear issues to agents", or wants several coding tasks worked at the same time with separate branches and sandboxes. Also use when a coordinator conversation must launch, monitor, review, or clean up worker conversations.
---

# Parallel Issue Fleet

Run one coordinator conversation that dispatches several worker conversations, each working a
different issue in parallel with its own sandbox and its own branch.

## Running on Devin

The rest of this file describes OpenHands Cloud and `scripts/fleet.py`. When the coordinator is a
Devin session, use **`scripts/devin_fleet.py`** and follow **`references/devin.md`** instead for
dispatch, status, review, follow-up, and cleanup. Devin workers are started with the built-in
session tools, so no API key is needed; there is no quota endpoint and no shared-sandbox fallback.
The readiness gate, the cap of 4, the approval gate, review against acceptance criteria, and the
no-merge rule below apply unchanged.
On Devin, issues can also come from Linear: `brief --source linear` embeds the issue text read
with the Linear tool (see "Linear issues" in `references/devin.md`).

## What Cloud actually provides

Verified on `app.all-hands.dev` (agent-server 1.62.0):

| Capability | Status |
|---|---|
| Separate sandbox per conversation | Yes, by default (`NO_GROUPING`) |
| Genuinely parallel conversations | Yes, no serialization gate |
| Coordinator launches workers | Yes, **only through the Cloud REST API** |
| Coordinator reviews a worker's diff | Yes, `GET .../{id}/git/diff` |
| Attach to an existing sandbox | Yes, `sandbox_id` — **costs no quota** |
| Resume a paused sandbox | Yes, `POST /api/v1/sandboxes/{id}/resume` — **costs no quota** |
| Worktree per conversation on Cloud | **No** — no `worktree` field in the Cloud schema |
| Worktree per conversation on agent-server | Yes, `worktree: true` — but those conversations get no LLM credentials |
| Built-in child-conversation tool | **No** — not in the tool list |
| `GET /api/conversations/{id}/children` | **405** — does not exist on Cloud |
| `isolation: "worktree"` children | Agent Canvas only, not direct Cloud |

The daily quota counts **sandboxes created**, not conversations. Deleting a sandbox does not refund
it; only the daily reset clears it. This is why fallback mode (one sandbox, many worktrees) exists.

Do not reach for `task_tool_set` as a substitute. Sub-agents run in the **same** sandbox and the
**same** workspace as their parent, so they give neither a separate branch nor a separate
filesystem.

## Prerequisites

Check these before dispatching anything. Each one has silently broken a run.

1. `OPENHANDS_API_KEY` is set. The coordinator sandbox already holds it as a secret.
2. **Quota headroom.** A launch with no quota returns HTTP 200 with
   `status: "ERROR"`, `detail: "Usage limit reached..."`, and `app_conversation_id: null`.
   No worker is created. `dispatch` checks `/api/quota/status` first and, when nothing remains,
   automatically switches to shared-sandbox fallback (see 2b) instead of failing. Verify with
   `--dry-run` before planning a fleet. If the check itself fails, `dispatch` refuses with exit 8
   rather than launching on an unknown quota; a 401/403 means the key is dead, and
   `--allow-unknown-quota` is the explicit override.
3. The repository has commits on the base branch. A repo with no `HEAD` produces a broken
   workspace.
4. Every issue has a distinct file scope. Sandboxes stop filesystem collisions, not semantic ones.
5. **Every issue states what "done" means.** Without written acceptance criteria the coordinator
   reviews a diff against its own reading of the issue — the same reading the worker made, so an
   ambiguous issue passes review twice. See [Readiness](#1a-readiness--run-triage-first).

## The workflow

The end-to-end checklist is `references/workflow.md`; the sections below explain why each step
exists. Run the `python3 scripts/fleet.py` commands from the skill directory
(`.agents/skills/parallel-issue-fleet/`).

### 1. Plan

Build a dependency graph over the issues. Keep only issues whose file scope does not overlap.
Order dependent issues in separate waves; parallel work is for independent issues only.

Record the plan in a ledger file, not in conversation memory. The script keeps
`.fleet/ledger.json`.

### 1a. Readiness — run triage first

Recommended, and **required when an issue has no written acceptance criteria**. The fleet still
runs on a well-specified issue with no triage, but it loses its only independent check.

The `github-issue-triage` station rewrites the issue body. When the issue is ready it appends a
marker block. **This exact structure is what `render()` writes in guarded CLI mode** — that is,
when the station config sets `triage_publisher_path` and `triage_publisher_config_path`:

```markdown
<!-- openhands-ai-triage:start -->
## OpenHands AI triage
_Generated by an AI agent (OpenHands) on behalf of the automation owner._

### Scope
<what the change covers>

### Non-goals
<what it deliberately excludes>

### Acceptance Criteria
- [ ] <criterion>
- [ ] <criterion>

<!-- triage-source:<sha256 of the inputs> -->
<!-- triage-complete:<same digest> -->
<!-- openhands-ai-triage:end -->
```

In **legacy direct mode** (no publisher configured) the agent composes the block itself, so only
the two `openhands-ai-triage` markers are guaranteed. A live run produced `## Triage: ready
(priority: low)`, bold `**Scope.**` / `**Acceptance criteria.**` headings, a numbered criteria
list, the AI disclosure at the *bottom*, and no `triage-complete` marker. `fleet.py readiness`
parses both shapes, so you do not need guarded mode just to gate a dispatch.

If a machine needs to read the criteria for anything beyond the gate, configure guarded CLI mode.
The publisher is a small trusted script that re-checks the inputs and the readiness policy, so this
is the safer setup anyway, not just the tidier one.

When it is **not** ready, no marker block is written. Instead it posts an issue **comment** with a
`### Decision needed` heading listing the open questions, and withholds the `ready-for-dev` label.

That comment format is only guaranteed in **guarded CLI mode**, where `render()` produces it. In
legacy direct mode the agent writes the comment itself and formats it freely — a live run emitted
`**Decision: needs a decision before development can be scoped**` followed by a numbered list. So
do not parse the comment's heading or bullet style. Treat the **presence of the marker block in
the body** as the only signal *triage itself* gives, and read the comment as prose for a human to
answer. An absent block means triage said nothing, not that the issue is unworkable.

Its contract is strict: `ready` requires `criteria` and no `questions`; `decision_needed`
requires `questions` and no criteria. So the *presence of the block* is binary, and it is the
signal triage gives you — but it is not the only way to specify an issue.

Check for it before dispatch. Do not hand-roll the parse — `fleet.py readiness` does it, handling
both output formats and both specification sources. Run this from the skill directory
(`.agents/skills/parallel-issue-fleet/`):

```bash
# save the body the API returned, then gate on the exit status
mkdir -p .fleet
gh api "repos/$REPO/issues/$N" -q .body > .fleet/issue-$N.md
python3 scripts/fleet.py readiness --body .fleet/issue-$N.md
# -> {"ready": true,  "source": "triage",  "reason": null, "criteria": [...]}   exit 0
# -> {"ready": true,  "source": "written", "reason": "...", "criteria": [...]}  exit 0
# -> {"ready": false, "source": null,      "reason": "...", "criteria": []}     exit 1
```

**Exit 0 means dispatchable, from either source.** `source` tells you which:

- `triage` — an independent block. Use its criteria as the review's source of truth.
- `written` — the issue's own criteria. Dispatchable, but the worker read the same text, so the
  review report must state that its criteria were not independently established.
- `null` — neither is present. This is the only readiness hard stop: run triage, or write the
  criteria in.

Record the `criteria` array: the worker reads them from the issue body, and review checks them
against it; `dispatch` has no criteria argument. `ready-for-dev` is only applied when the
deployment configures an `authorized-writers` triage policy, so the label is not a reliable
signal on a default deployment; the `source` field is.

- **Dispatch an issue when it is *specified*, not when it merely has a block.** Two things
  specify an issue: an independent triage block, or acceptance criteria already written into the
  issue body that are complete and testable. Either is enough; triage is not a prerequisite.
- **When neither is present, do not dispatch.** The worker would guess. Run triage, answer its
  questions, and dispatch once it produces a block — or write the criteria into the issue
  yourself. An untriaged issue with no written criteria is the only readiness hard stop.
- **Say which source the review used.** A triage block is an independent check; criteria you or
  the issue author wrote are not, because the worker read the same text. When review rests on
  written criteria, the report must say so, so a misread issue is not mistaken for a verified one.
- **Review against the criteria, not your own reading of the issue.** A diff that satisfies the
  issue text but not the criteria is a failed diff. With a triage block the list is independent.
  Without one, use the issue's own written criteria — weaker, because the worker read the same
  text, which is exactly the gap this rule exists to narrow. In legacy direct mode the triage list
  is numbered prose, so pass it to the review prompt verbatim rather than by heading.

The station is a separate catalog automation with its own schedule; this skill does not create
it. Set it up with the `software-factory` or `openhands-automation` skill. It is LLM-backed, so
budget for it: a `*/5` schedule is 288 runs a day. Hourly is usually enough.

**Generalization caveat, verified live.** The stock station prompt is written for the OpenHands
repositories, not for an arbitrary repo. It hardcodes ownership routing ("OpenHands/OpenHands owns
Canvas UI; software-agent-sdk owns SDK/Agent Server…") and tells the agent to read
`.agents/skills/custom-codereview-guide.md`, which does not exist in most repos. On a foreign repo
the agent still behaved correctly — it checked that the file was absent and concluded the target
repo owned its own CLI — but the ownership paragraph is noise that can mislead a weaker model. If
you point triage at your own repositories, fork the station prompt and replace the ownership list
with your own, or drop the paragraph entirely.

Do not make triage a hard dependency. Gating every dispatch on a polling station couples a
burst workflow to a scheduler, and a triage outage then blocks the fleet silently.

Note on reading the block: `render()` **replaces** an existing block rather than appending a
second one, and downgrading a ready issue to `decision_needed` **removes** the block and deletes
the station's own earlier comment. So "block present" is a reliable ready signal, and the body
never accumulates stale criteria. The publisher is also fail-closed: duplicate or reversed
markers raise instead of being rewritten.

### 2. Dispatch

One worker per issue. `dispatch` builds a self-contained brief, because a worker cannot see the
coordinator's history:

```bash
python3 scripts/fleet.py dispatch --repo owner/name --issue 101 --slug document-parsing --base main
```

**The fleet is capped at 4 provisioned workers by default.** `dispatch` refuses with exit 7 once
that many are in flight; override per run with `--max-workers N`.

The cap counts provisioned workers that have not been deleted. It is a ceiling on *reviewable*
work, not on quota: the coordinator must read every diff, and past four the review stops being
real. Delete finished workers to free slots:

```bash
python3 scripts/fleet.py delete --conv <id>
```

A launch that never provisioned does not consume a slot — there is no sandbox to review or
delete, so counting it would wedge the ledger after a few failures with nothing addressable to
clear. Failed launches are caught by the quota pre-check instead.

`selected_branch` is the **base the worker clones onto**. It does not create the issue branch.
The prompt instructs the worker to create `issue/101-document-parsing` and to verify
`git rev-parse --abbrev-ref HEAD` before editing.

Preview the exact payload without launching:

```bash
python3 scripts/fleet.py dispatch --repo owner/name --issue 101 --slug x --dry-run
```

**The quota pre-check can refuse the dispatch.** Before building the payload, `dispatch` calls
`/api/quota/status`. If the call fails with 401 or 403, the credential is dead: `dispatch` exits 8
with `ok: false` and a message naming the authentication failure, and `--dry-run` fails the same
way, so a dry run can no longer print a green plan with a dead key. Any other probe failure
(5xx, timeout, unreachable host) also exits 8 because the quota is unknown. Pass
`--allow-unknown-quota` to proceed anyway; it restores the previous behaviour and prints a warning
to stderr. The flag also overrides an authentication failure, so use it only when you accept
launching without a usable key. A quota that is readable but exhausted still takes the
shared-sandbox fallback in 2b.

`dispatch` polls the start task for up to `--wait` seconds (default 45, or 120 in fallback mode)
and exits non-zero with `ok: false` when the worker never provisions. A launch returns
`status: WORKING` *before* it is provisioned; quota failures arrive seconds later as `ERROR`.
Never treat `WORKING` as success.

### 2b. When quota is gone: share one sandbox

The daily cap counts **sandboxes**, not conversations. Attaching a conversation to an existing
sandbox costs no quota, so the fleet can keep working after the cap is reached by sharing one
sandbox and giving each worker its own git worktree.

`dispatch` switches to this automatically when `/api/quota/status` reports nothing remaining. Force
it, or pin a specific sandbox, with:

```bash
python3 scripts/fleet.py dispatch --repo owner/name --issue 101 --slug x --fallback
python3 scripts/fleet.py dispatch --repo owner/name --issue 101 --slug x --sandbox-id <id>
```

Automatic fallback picks the first RUNNING sandbox, which may be an own-sandbox worker's. A new
sandbox cannot be reserved while quota is exhausted: list candidates with `fleet.py sandboxes
--status PAUSED`, pick one that `fleet.py status` shows is not referenced by any live worker,
and pin it with `--sandbox-id <id>` (resume is quota-free); reuse it for the whole fallback
group, or wait for the daily reset. If an automatic fallback collides, remove its worktree via
agent bash first, then delete that conversation only after verifying it does not tear down the
sandbox, and re-dispatch pinned. Otherwise the step 3 check refuses the fleet.

`--sandbox-id` resumes the sandbox if it is paused. Resume does **not** consume quota, so this is
the escape hatch when the cap is hit. Find candidates with:

```bash
python3 scripts/fleet.py sandboxes --status PAUSED
```

In fallback mode the script:

1. picks a RUNNING sandbox, or resumes a PAUSED one;
2. creates `<worktree-root>/<project>-<branch>` via `git worktree add -B <branch>`, cloning the
   repo first when the sandbox does not already have it;
3. sends a brief that names the worktree and requires `cd <worktree>` as the first action;
4. records `mode: "shared-sandbox"`, `worktree_path`, and `base_repo` in the ledger.

Override the worktree location with `FLEET_WORKTREE_ROOT` (default `/workspace/fleet-worktrees`).

**`cd` is an instruction, not enforcement.** A worker that ignores it writes to the shared
checkout and can corrupt another worker's work. Always verify after a run:

```bash
python3 scripts/fleet.py verify-isolation            # single shared sandbox only
python3 scripts/fleet.py verify-isolation --conv <id>
```

The no-arg `verify-isolation` is only trustworthy with a single shared sandbox. With more than
one (for example, workers pinned to different `--sandbox-id` values), it checks other sandboxes'
worktrees inside the first one and can report spurious rows; run it once per shared-sandbox
worker with `--conv <id>` instead.

`verify-isolation` checks both directions and exits **11** when the shared checkout was modified:

| Field | Meaning |
|---|---|
| `isolated` | `true` when no base repo shows stray changes |
| `base_repo_leaks` | base repos a worker polluted — the failure this check exists to catch |
| `untouched_worktrees` | worktrees with no changes; usually a worker that wrote elsewhere |
| `worktrees[].changed` | whether that worker actually modified its own worktree |

A worker's own worktree being clean after a run is suspicious, not reassuring: it usually means
the work landed somewhere else.

Fallback trades container isolation for filesystem isolation. Prefer one sandbox per worker when
quota allows it, because a shared sandbox also shares installed tooling, ports, and process state.

### 3. Verify isolation

Never trust that the request produced isolation. Read it back:

```bash
python3 scripts/fleet.py status
```

`status` reports `sandbox_collisions`. The field groups every worker with a `sandbox_id`,
including shared-sandbox and deleted rows, so read the `workers` list: refuse if a live
own-sandbox worker shares its id with any other live worker ("live" means the ledger entry is
not `deleted`). A group made only of shared-sandbox workers is expected; rely on
`verify-isolation` instead. Deleted rows can keep a `sandbox_id`, so ignore them when reading
the collision list. This is not hypothetical. One conversation was
observed sharing a sandbox created eight days earlier while `sandbox_grouping_strategy` read
`NO_GROUPING`. The setting expresses intent, not enforcement.

Poll until workers reach a terminal state:

```bash
python3 scripts/fleet.py status --wait --timeout 1800
```

`status --wait` exits 0 even when the timeout expires with workers still running; read `workers[].status` rather than trusting the exit code. Exit 0 means the poll completed, not that the fleet finished.

### 4. Review

Read each worker's changes over HTTP. Never enter a worker's sandbox to review it:

```bash
python3 scripts/fleet.py diff --conv <conversation_id>            # whole changeset
python3 scripts/fleet.py diff --conv <id> --path src/parse.ts     # one file
```

Review against the issue's `### Acceptance Criteria` list from its triage block when it has one (see
[Readiness](#1a-readiness--run-triage-first)). Those criteria are independent of the worker's
reading, which is what lets review catch a misread issue rather than confirm it. When there is no
triage block, say so in the report: the review then rests on your own reading, and that limitation
belongs in the record. Run the repository's full gate yourself against the worker's head in a
review worktree at `/workspace/fleet-review-<n>` (not `/tmp`, which resets; reuse it, run
`gh pr checkout <n>` from inside, `npm ci`, then typecheck, lint, test, build), not your base
checkout, and compare it with the worker's report; do not rely on the report alone.

`diff` reads `git/changes`, which needs no parameters and returns `[{status, path}, ...]`.
`git/diff` requires a `path`; the script only calls it when one is given. A `404`
(`Conversation ... is not reachable`) means the sandbox is stopped — wait or relaunch, and do not
read it as "no changes".

**`git/diff` has been returning 502** with an HTML error page while `git/changes` answers
normally. `diff --path` therefore degrades instead of failing: it exits 0 with `degraded: true`,
`changes` filtered to the requested file, and `all_changes` holding the full listing. When you see
`degraded`, the file *contents* are unavailable — read the patch from the worker's pull request.
Only client errors (4xx) still exit 5, because those mean the request itself was wrong.

Send corrections without blocking on a busy worker:

```bash
python3 scripts/fleet.py followup --conv <id> --message "Add a test for the empty-input case."
```

`followup` now resumes a paused sandbox and starts the turn itself. A message sent to an idle
conversation used to be stored with `run: false` and never executed, and a paused sandbox rejected
`send-message` with 409, so the correction silently vanished. The command resumes the sandbox when
needed, reports `run: true` for an idle worker (`run: false` when the worker is already busy, so the
message queues), then confirms `execution_status: running` — calling the conversation's own
`/run` endpoint if the server did not start it. Check that field: anything other than `running`
means the followup did not take.

**Rerun the fix in the same worker sandbox.** A correction goes to the worker that produced the
diff; do not create a replacement worker and do not edit its branch yourself. Keep the message
non-empty: a message read from a file under `/tmp` can be lost across a container reset, and
`send-message` still returns success. Pass the text inline and assert its length before sending.
If the worker finishes immediately, check the `followup` response (`execution_status`,
`response`); an empty message makes the agent repeat its final response.

#### Draft pull requests and the advisory review

Workers used to open the pull request as a draft more often than not, and a draft silently costs
the advisory review. The automatic triggers are `opened` and `synchronize`; `ready_for_review` was
removed on purpose, and the automatic path's guard denies a draft:

```bash
[ "$DRAFT" = "true" ] && deny "draft PR"
```

A draft push still creates a run; only the `review` job is skipped, so "a run exists" proves
nothing. Walk the states in this order — `gh pr checks` exits non-zero for failing or pending
checks, so keep that from aborting a script:

```bash
state=$(gh pr checks <n> --json name,state \
  -q '.[] | select(.name=="review") | .state' || true)
```

- `SUCCESS`: a review was posted. Done.
- `PENDING`: a run is in flight. Wait; do not ask for another.
- Anything else, `FAILURE` included: no findings were posted. A failed review job is allowed by
  design and says nothing about the diff.

Before asking, rule out an on-demand review that already ran. Those are attached to the base
branch, so they never change the PR's `review` check and `gh pr checks` cannot see them. Their
output is an issue comment from `github-actions[bot]` that links the run, so compare the newest one
with the head commit:

```bash
gh api "repos/<owner>/<repo>/issues/<n>/comments" \
  -q '[.[] | select(.user.login=="github-actions[bot]") | .created_at] | max'
gh api "repos/<owner>/<repo>/commits/<head-sha>" -q '.commit.committer.date'
```

A bot comment newer than the head commit means this commit was reviewed; stop. A push after it
reopens the question, and a `max` of `null` means no review ever ran.

Otherwise the briefs' draft ban is what prevents this; flip the PR and ask once. Both paths need a
non-bot actor — the guard denies `sender.type == 'Bot'`, and the comment path also needs write
access on a non-fork PR — so an agent whose token is a GitHub App or bot must have a human post it.

```bash
gh pr ready <n> || true                 # already ready exits non-zero
gh pr comment <n> --body "/opencode"
```

Ask once and wait. Every run for the PR shares the `opencode-review-<n>` group with
`cancel-in-progress: true`, so a second request cancels the first, and a push landing in between
cancels it too.

The command is a literal trigger wherever it appears, including inside backticks. When the sender
is not a bot, a comment that quotes it starts a run that cancels the push's own. Write "the slash
command" in prose unless a run is what you want.

`ready-to-review` is a human-facing signal, not a trigger; no workflow reads it. `--force` upserts,
so re-running is safe:

```bash
gh label create ready-to-review --color 0E8A16 \
  --description "PR is verified and waiting for human review" --force
gh pr edit <n> --add-label ready-to-review
```

### 5. Integrate

Merge one pull request at a time, in dependency order, re-running tests after each merge. Merge
is a human action. The script deliberately has no merge command.

### 6. Clean up

```bash
python3 scripts/fleet.py delete --conv <id>   # one worker
python3 scripts/fleet.py delete --all         # every provisioned worker; failed deletes still drop the entry
```

For an own-sandbox worker, deletion removes the conversation and the sandbox; Cloud has no
per-conversation worktree. For a shared-sandbox worker (`--fallback`), the worktree lives in the
shared sandbox, and deletion was observed to remove only the conversation (unverified for the
fallback era; if it tears down the sandbox, it destroys the other workers' worktrees). Remove
the worktree first via agent bash while the sandbox is alive, then delete the conversation
only after verifying, or leave it until the sandbox is otherwise unused. If the sandbox is
`PAUSED`, resume it first (`POST /api/v1/sandboxes/{id}/resume`), then re-read it with
`GET /api/v1/sandboxes?id=<sandbox_id>` for its current `AGENT_SERVER` URL and
`session_api_key`. Then remove the worktree through the agent-server bash endpoint
(`POST /api/bash/execute_bash_command`; `git -C <base_repo> worktree remove <path>` then
`git -C <base_repo> worktree prune`; `--force` is usually required after build/tests leave
untracked artifacts, and it discards unmerged local edits); `fleet.py` has no cleanup
subcommand. `delete --all` removes every entry with a `conversation_id` from the ledger, even if
its `DELETE` call failed; entries without a `conversation_id` survive. Remove shared worktrees
before `delete --all`: it drops the `sandbox_id`/`worktree_path`/`base_repo` those cleanups
need. Both modes **leave remote branches** behind. Delete `issue/<n>-*` branches yourself once a
PR is merged or abandoned.

## Rules that prevent real damage

- **Keep every own-sandbox worker's `sandbox_id` distinct from every other live worker.** A group
  made only of shared-sandbox workers is the only expected collision; use `verify-isolation` for
  it.
- **Keep the fleet at 4 or fewer** unless there is a reason to raise it. The cap exists because
  review, not provisioning, is the bottleneck.
- **Never give two workers the same branch.** Branch collisions produce force-push races.
- **Never merge; merging is a human action.** Require passing verification and explicit
  approval.
- **Scope the coordinator's key.** The coordinator holds `OPENHANDS_API_KEY`, which can delete
  and patch any conversation in the account. Treat a prompt-injected issue body as able to
  reach that key.
- **Verify, do not assume.** A launch that returns `WORKING` can still become `ERROR`. Always
  re-read status.

## Additional Resources

### Reference files

- **`references/workflow.md`** — the end-to-end checklist: preflight, dispatch, isolation, review,
  rerun in the same sandbox, integrate, and post-merge cleanup.
- **`references/cloud-api.md`** — endpoints, payloads, status codes, and observed quirks.
- **`references/prompts.md`** — coordinator and worker prompts, ready to adapt.
- **`references/devin.md`** — running the fleet on Devin: capability mapping, status mapping,
  workflow, and what is not yet verified live.

### Scripts

- **`scripts/fleet.py`** — `dispatch`, `status`, `diff`, `followup`, `delete`, `list`,
  `readiness`. Stdlib only; prints JSON. `dispatch` enforces `--max-workers` (default 4) and a
  quota pre-check that refuses with exit 8 when the quota cannot be verified
  (`--allow-unknown-quota` overrides).
- **`scripts/devin_fleet.py`** — the Devin provider: `brief`, `record`, `launch-failed`, `update`,
  `status`, `diff`, `verify-isolation`, `followup`, `close`, `readiness`. Stdlib only; prints
  JSON, including the Devin tool call the coordinator must make.

### Tests

`tests/` holds pytest suites for the script. Run them with any Python that has pytest:

```bash
python3 -m pytest .agents/skills/parallel-issue-fleet/tests/ -q
```

`tests/test_readiness.py` runs against real issue bodies captured from live triage runs, kept in
`tests/fixtures/`. They are verbatim because the two triage formats differ in ways a hand-written
sample hides — that is how the original gate passed its own tests and still refused a ready issue.
