Add a `count` subcommand that prints the number of open (not done) tasks as a single integer to stdout, exit code 0. When every task is done it prints 0. `--json` is not required. Add tests for a mixed list and for an empty store. Do not change existing subcommands.

<!-- openhands-ai-triage:start -->
## Triage: ready (priority: low)

**Ownership.** This repository owns the change: `count` belongs in the argparse CLI at `src/pm_pilot_todo/cli.py`, reading through `src/pm_pilot_todo/store.py`. OpenHands Canvas, the Agent SDK, the automation service, and extensions are not involved.

**Scope.** Add one `count` subcommand to the argparse CLI in `src/pm_pilot_todo/cli.py` — a subparser plus a `_handle_count` handler registered in `run()`'s handler map — that prints the number of tasks with a false `done` flag as a single integer line on stdout and exits 0. Take the number from the existing store read path, `store.list_tasks(path)`, which already drops done tasks and returns `[]` when the store file is absent; no new store function is required and `store.py` stays untouched. Add CLI tests in `tests/test_cli.py` for a mixed open/done list and for an empty store.

**Non-goals.** No `--json` flag or structured output for `count`. No change to the arguments, output, or exit codes of `add`, `list`, `done`, or `rm`. No new store API, and no change to the JSON store format or `SCHEMA_VERSION`. No `--all` or `--priority` filters on `count`. No new runtime dependencies, linter, type checker, or CI. No work on the unmerged `factory/001-clear-all-tasks` branch or the separate `clear` requests in #4 and #5.

**Acceptance criteria.**
1. With a store holding 2 open and 1 done task, `pm-pilot-todo count` writes exactly `2` followed by a newline to stdout, nothing to stderr, and exits 0.
2. With no store file, `count` writes `0` and exits 0, and creates no store file.
3. With a store whose tasks are all `done: true`, `count` writes `0` and exits 0.
4. With a corrupt store file, `count` writes an `error: ...` line to stderr, nothing to stdout, and exits 1 — the same handling `list` already has.
5. A task record with no `done` key counts as open, matching `store.list_tasks`'s `t.get("done", False)`.
6. `count` leaves the store file byte-identical; it performs no write.
7. `add`, `list`, `done`, and `rm` are unchanged: their existing tests pass unmodified and their stdout and exit codes stay the same.
8. New tests in `tests/test_cli.py` cover a mixed open/done list and an empty store through the `tmp_store` fixture, assert stdout and exit codes rather than internals, and write only under `tmp_path`.

Priority is low: the request adds a small read-only subcommand, and no user pain, support evidence, or production impact is recorded.

`ready-for-dev` is not applied. This repository documents no readiness policy or checker — no `.github/`, no `CONTRIBUTING`, and no `AGENTS.md` on `main` — so the grant is withheld until a policy exists.

Verification for the eventual change: `.venv/bin/python -m pytest -q` (the suite is the only gate; the system Python is PEP 668-managed and its third-party pytest plugins can make `test_no_third_party_cli_imports` fail spuriously).

This triage was written by an AI agent (OpenHands) on behalf of the automation owner (tcyber925-del).

<!-- triage-source:0000000000000000000000000000000000000000000000000000000000000000 -->
<!-- openhands-ai-triage:end -->
