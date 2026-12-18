# Running the fleet on OpenCode

The fleet is provider-neutral above the dispatch line: readiness gate, worker
cap, branch naming, worker brief, ledger, review rules, and isolation checks.
OpenCode replaces Devin's session tools with its own `subagent` tool and git
worktrees.

Run commands from the skill directory (`.opencode/skills/parallel-issue-fleet/`).
The ledger is `.fleet/ledger.json` (override with `FLEET_LEDGER`). Worktrees
default to `/tmp/opencode/fleet-worktrees` (override with `FLEET_WORKTREE_ROOT`).

## Capability mapping

| Fleet operation | Devin / OpenHands | OpenCode |
|---|---|---|
| Start a worker | `devin_session_create` / `POST /app-conversations` | `subagent` with `agent: "general"` (always background) |
| Worker isolation | own cloud sandbox | one git worktree per worker, created by `brief` |
| Worker status | session `status` / `status_detail` | the child's `<background-result>`; record it with `update` |
| Wait for a worker | `notify_on_response` wake-up | the harness notifies you when the child goes idle; never poll |
| Review the changes | `git/changes`, `git/diff` | `gh pr diff`, or `git diff <base>...HEAD` in the worktree |
| Follow-up | `devin_session_interact action=message` | `subagent` again with the child's `sessionID` |
| Clean up | `terminate` / `DELETE` | `git worktree remove --force`, then drop the ledger slot |
| Quota pre-check | `/api/quota/status` | none; the cap of 4 is local and reviewed |
| Shared-sandbox fallback | one sandbox, many worktrees | not needed; worktrees are the isolation model |

## Why worktrees

`subagent` children share the coordinator's filesystem and checkout. Without
isolation, two workers editing the same file race, and a push from one worker
can carry the other's uncommitted changes. `brief` therefore creates
`issue/<n>-<slug>` in its own directory before the subagent starts.

The brief tells the worker to `cd` into the worktree first. That is an
instruction, not enforcement, which is why `verify-isolation` is mandatory:
it checks that the base checkout is clean, that each worktree is on its expected
branch, and that each worker actually changed its own worktree.

## The editable-install trap

This repository's `.venv` contains an editable install whose `.pth` file points
at the base checkout's `src`. A worker that runs the shared venv's pytest from
its worktree would silently test base code. The brief requires:

```bash
PYTHONPATH=<worktree> python -c "import src; print(src.__file__)"
```

and that the printed path is under the worktree. `PYTHONPATH` precedes
site-packages, so the worktree wins. If a worker hits missing dependencies,
create a per-worktree environment (`uv venv && uv pip install -e ".[dev]"`)
instead.

## This repository's gate

Workers and reviewers run, from the worktree:

```bash
pytest tests/ -v -k "not slow"
ruff check .
mypy src/
pre-commit run --all-files   # when hooks are installed
```

`python -m src.main` needs Ollama, so chat/lesson-plan tests are `slow` and
excluded. Tests use in-memory SQLite (`tests/conftest.py`), so parallel workers
do not share database state; a worker that deliberately runs Postgres-backed
tests should use its own schema.

## Status mapping

`update` maps the status the coordinator reports to a fleet state. Anything not
recognised is `unknown`, and `update` exits 6 on `failed` or `unknown`, so
neither can pass as success.

| Reported status | Detail | Fleet state |
|---|---|---|
| `new`, `claimed`, `queued`, `working`, `running` | empty or `working` | `working` |
| `working` / `running` | `waiting_for_user`, `waiting_for_approval`, `blocked` | `needs_attention` |
| `working` / `running` | `finished` | `review_ready` with a PR, else `finished_no_pr` |
| `finished`, `done`, `completed`, `exit` | any | `review_ready` with a PR, else `finished_no_pr` |
| `failed`, `error` | any | `failed` |
| `suspended` | any | `needs_attention` |

Record the PR with `update --pr <url>` as soon as the worker reports one.

## Linear issues

This repository tracks GitHub issues; Linear is optional. `brief --source
linear --body <file>` dispatches a Linear issue whose text the coordinator read
with its Linear tool. Workers never look it up, so they need no Linear access.
Everything after dispatch is identical, and the PR is still on GitHub.

## What is not verified here

A live worker dispatch through `subagent` has not been exercised end to end.
The readiness gate, ledger, worktree creation, cap, and isolation checks are
covered by the test suite; treat the first live wave as a dry run and read
`verify-isolation` before trusting it.
