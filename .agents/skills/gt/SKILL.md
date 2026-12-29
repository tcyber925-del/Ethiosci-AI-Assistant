---
name: gt
description: Manage this repo's git worktrees with the `gt` orchestrator (scripts/Git-Worktree) — list, switch, create, and remove worktrees under .worktrees/ as configured in .gt/config.json. Use for worktree tasks or when asked to work on a separate branch without switching the main checkout.
---

# gt — Git Worktree Orchestrator

Repo copy of the user-level `~/.opencode/skills/gt/SKILL.md` referenced in `AGENTS.md`.
Full docs: `scripts/Git-Worktree/README.md`.

## Install (once per machine)

```bash
bash scripts/Git-Worktree/install.sh   # copies gt to ~/.local/bin and adds a ~/.zshrc function
```

The installer edits `~/.zshrc`; ask the user before running it. Without the shell function,
`gt switch <name>` only prints the path — `cd` into it yourself.

## Commands

| Command | Action |
|---------|--------|
| `gt list` | Name, branch, status (clean/DIRTY/missing), path |
| `gt switch <name>` | cd into a worktree (`.` or `root` returns to the project root) |
| `gt create <name> [branch] [--no-config]` | New branch + worktree + config entry |
| `gt remove <name> [--force]` | Remove worktree + config entry |
| `gt init [--auto-detect]` | Bootstrap `.gt/config.json` |

Skip `-o` / `gt opencode <name>`: they launch the OpenCode TUI.

## This project

Worktrees live in `.worktrees/` (see `.gt/config.json`): `agents`, `bot`, `frontend` (on `main`),
`backend` (`ethibio-knowledge-platform`), `memory-timeline`
(`feat/memory-timeline-misconceptions`), `refactor-landing-architecture`. Entries with
`auto_attach: true` are created on first `switch`.

Never `gt remove --force` a DIRTY worktree without asking — it discards uncommitted work.
