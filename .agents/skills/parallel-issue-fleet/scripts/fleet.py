#!/usr/bin/env python3
"""Dispatch and supervise parallel OpenHands Cloud worker conversations.

One coordinator conversation owns a ledger of workers. Each worker is a separate
Cloud conversation with its own sandbox and its own issue branch. This script is
the orchestration layer: it launches workers, polls them, inspects their diffs,
and deletes them. It never merges.

Stdlib only. Every command prints JSON so a coordinator can parse results.

Usage:
    fleet.py dispatch --repo owner/name --issue 101 --slug document-parsing \
        --base main [--dry-run]
    fleet.py dispatch ... --fallback        # share one sandbox when quota is gone
    fleet.py dispatch ... --sandbox-id <id> # pin workers to a specific sandbox
    fleet.py status  [--wait] [--timeout 1800]
    fleet.py diff    --conv <id>
    fleet.py followup --conv <id> --message "..." [--run]
    fleet.py delete  --conv <id> | --all
    fleet.py list
    fleet.py sandboxes [--status PAUSED]
    fleet.py verify-isolation [--conv <id>]
    fleet.py readiness --body issue.md     # 0 dispatchable, 1 unspecified; JSON on stdout

Environment:
    OPENHANDS_API_KEY   Cloud API key (required)
    OH_CLOUD_BASE       API base, default https://app.all-hands.dev
    FLEET_LEDGER        ledger path, default .fleet/ledger.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_BASE = "https://app.all-hands.dev"
DEFAULT_LEDGER = ".fleet/ledger.json"

TERMINAL_START_STATES = {"ERROR", "FAILED", "CANCELLED", "COMPLETED", "FINISHED"}


class ApiError(RuntimeError):
    """An API call failed. Carries the HTTP status so callers can branch on it."""

    def __init__(self, status: int, path: str, detail: str) -> None:
        self.status = status
        self.path = path
        self.detail = detail
        super().__init__(f"{status} {path}: {detail}")


def api_key() -> str:
    key = os.environ.get("OPENHANDS_API_KEY", "").strip()
    if not key:
        die("OPENHANDS_API_KEY is not set", 2)
    return key


def base_url() -> str:
    return os.environ.get("OH_CLOUD_BASE", DEFAULT_BASE).rstrip("/")


def die(message: str, code: int = 1) -> None:
    print(json.dumps({"ok": False, "error": message}), file=sys.stderr)
    raise SystemExit(code)


def request(method: str, path: str, payload: dict | None = None, timeout: int = 60):
    url = f"{base_url()}{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("X-Session-API-Key", api_key())
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode() or "null"
            return json.loads(body)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode()[:500]
        raise ApiError(exc.code, path, detail) from None
    except urllib.error.URLError as exc:
        raise ApiError(0, path, f"unreachable: {exc.reason}") from None
    except TimeoutError:
        raise ApiError(0, path, f"timed out after {timeout}s") from None


def items_of(body):
    """Cloud endpoints wrap lists in `items` inconsistently; accept both shapes."""
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        return body.get("items") or body.get("data") or []
    return []


def absolute_request(
    method: str, url: str, payload: dict | None = None, session_key: str | None = None, timeout: int = 60
):
    """Call an absolute URL (a sandbox agent-server) instead of the Cloud base.

    The agent-server authenticates with the conversation's own session key, not
    the Cloud API key that `request()` sends.
    """
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if session_key:
        req.add_header("X-Session-API-Key", session_key)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode() or "null"
            return json.loads(body)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode()[:500]
        raise ApiError(exc.code, url, detail) from None
    except urllib.error.URLError as exc:
        raise ApiError(0, url, f"unreachable: {exc.reason}") from None
    except TimeoutError:
        raise ApiError(0, url, f"timed out after {timeout}s") from None


def conversation_row(conv: str) -> dict:
    body = request("GET", f"/api/v1/app-conversations?ids={urllib.parse.quote(conv)}")
    rows = items_of(body)
    if not rows:
        die(f"conversation {conv} not found", 4)
    return rows[0]


def start_conversation(conv: str, timeout: int = 60, interval: int = 2) -> str:
    """Make sure a worker's agent loop is running; return its execution_status.

    A sandbox can report RUNNING while the loop is idle. A message sent with
    `run: false` is stored but never executed, so a followup to a paused or idle
    worker silently does nothing. Resume the sandbox, then POST the
    conversation's own `/run` endpoint to start a turn.
    """
    row = conversation_row(conv)
    sandbox_id = row.get("sandbox_id")
    if sandbox_id:
        info = sandbox_info(sandbox_id)
        if info.get("status") == "PAUSED":
            resume_sandbox(sandbox_id)
    if row.get("execution_status") == "running":
        return "running"

    url = row.get("conversation_url")
    key = row.get("session_api_key")
    if not url or not key:
        die(f"conversation {conv} has no agent endpoint yet", 9)
    try:
        absolute_request("POST", f"{url.rstrip('/')}/run", {}, key)
    except ApiError as exc:
        die(f"could not start conversation {conv}: {exc}", 9)

    deadline = time.time() + timeout
    status = "unknown"
    while time.time() < deadline:
        status = conversation_row(conv).get("execution_status") or "unknown"
        if status == "running":
            return status
        time.sleep(interval)
    return status


# ---------------------------------------------------------------- readiness


TRIAGE_START = "<!-- openhands-ai-triage:start -->"
TRIAGE_END = "<!-- openhands-ai-triage:end -->"

# `github-issue-triage` has two output formats and they do not agree. Guarded
# CLI mode (config sets triage_publisher_path) runs render(), which emits
# `### Acceptance Criteria` with `- [ ]` checkboxes. Legacy direct mode has the
# agent compose the block, which a live run rendered as `**Acceptance
# criteria.**` followed by a numbered list. Only the two markers are guaranteed
# in legacy mode, so parse both shapes and never trust an inner heading alone.
_GUARDED_CRITERIA = re.compile(r"^###\s*Acceptance Criteria\s*$", re.IGNORECASE)
_LEGACY_CRITERIA = re.compile(r"^\*\*Acceptance criteria\.?\*\*\s*$", re.IGNORECASE)

# An issue that was never triaged may still carry its own acceptance criteria.
# Only an explicit heading counts; a passing mention of the phrase in prose does
# not, or every issue that discusses criteria would look dispatchable.
_WRITTEN_CRITERIA = re.compile(
    r"^(?:#{1,6}\s*|\*\*)\s*acceptance criteria\s*:?\s*(?:\*\*)?\s*$", re.IGNORECASE
)
_ANY_LIST_ITEM = re.compile(r"^(?:[-*]|\d+\.)\s+(?:\[[ xX]\](?:\s+|$))?(.*)$")
# A heading or a bold-only line starts the next section, so a criteria section
# that is empty must not borrow that section's list.
_SECTION_HEADING = re.compile(r"^(?:#{1,6}\s|\*\*[^*]+\*\*[.:]?$)")


def _collect_list(lines: list[str], start: int) -> list[str]:
    """Collect the list that follows a criteria heading, stopping at prose."""
    criteria: list[str] = []
    for line in lines[start:]:
        stripped = line.strip()
        if not stripped:
            continue
        if _SECTION_HEADING.match(stripped):
            break
        match = _ANY_LIST_ITEM.match(stripped)
        if match:
            text = match.group(1).strip()
            # A bare `- [ ]` or `1.` states nothing a reviewer could check.
            if text:
                criteria.append(text)
            continue
        if criteria and line[:1].isspace():
            # An indented line continues the criterion above it.
            criteria[-1] = f"{criteria[-1]} {stripped}"
            continue
        # Any other content ends the list: both triage formats and written
        # criteria are followed by prose (rationale, disclosure) that is not
        # itself a criterion.
        if criteria:
            break
    return criteria


def _criteria_from(block: str) -> list[str]:
    """Pull criteria out of a triage block in either supported format."""
    lines = block.splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if _GUARDED_CRITERIA.match(stripped) or _LEGACY_CRITERIA.match(stripped):
            return _collect_list(lines, index + 1)
    return []


def written_criteria(body: str) -> list[str]:
    """Criteria the issue itself states under an acceptance-criteria heading."""
    lines = body.splitlines()
    for index, line in enumerate(lines):
        if _WRITTEN_CRITERIA.match(line.strip()):
            return _collect_list(lines, index + 1)
    return []


def triage_block(body: str) -> str | None:
    """Return the text between the triage markers, or None when there is no block."""
    if TRIAGE_START not in body or TRIAGE_END not in body:
        return None
    start = body.index(TRIAGE_START) + len(TRIAGE_START)
    end = body.index(TRIAGE_END, start)
    if end < start:
        return None
    return body[start:end]


def readiness(body: str) -> dict:
    """Report whether an issue is specified well enough to dispatch.

    Two things specify an issue: a triage block, or acceptance criteria written
    into the body itself. Triage is preferred because its criteria are
    independent of the text the worker read; written criteria are accepted
    because the alternative is not dispatching a perfectly clear issue. The
    caller is told which one applied so review can state its own weakness.

    `ready-for-dev` is not a fallback signal: it is applied only when the
    deployment configures an authorized-writers triage policy.
    """
    block = triage_block(body)
    if block is not None:
        criteria = _criteria_from(block)
        if criteria:
            return {"ready": True, "source": "triage", "reason": None, "criteria": criteria}
        # A block that exists but cannot be read is a malformed block, not an
        # absent one. Do not fall back to written criteria here: triage spoke,
        # and silently ignoring it would hide the defect.
        return {
            "ready": False,
            "source": "triage",
            "reason": "triage block present but no readable criteria; the block may be "
            "malformed. Read it as prose before dispatching.",
            "criteria": [],
        }

    criteria = written_criteria(body)
    if criteria:
        return {
            "ready": True,
            "source": "written",
            "reason": "no triage block; dispatching on the issue's own acceptance criteria. "
            "These are not independent of the worker's reading, so the review report must "
            "say so.",
            "criteria": criteria,
        }

    return {
        "ready": False,
        "source": None,
        "reason": "no triage block and no written acceptance criteria; the issue is "
        "unspecified. Run triage and answer its questions, or write the criteria into the "
        "issue, then re-run.",
        "criteria": [],
    }


# ---------------------------------------------------------------- ledger


def ledger_path() -> Path:
    return Path(os.environ.get("FLEET_LEDGER", DEFAULT_LEDGER)).expanduser()


def load_ledger() -> dict:
    path = ledger_path()
    if not path.exists():
        return {"created_at": now(), "workers": []}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        die(f"ledger at {path} is not valid JSON", 2)


def save_ledger(ledger: dict) -> None:
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(ledger, indent=2) + "\n")
    tmp.replace(path)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def find_worker(ledger: dict, conv: str) -> dict:
    for worker in ledger["workers"]:
        if worker.get("conversation_id") == conv or worker.get("start_task_id") == conv:
            return worker
    die(f"no worker matching {conv} in ledger", 3)


def upsert_worker(ledger: dict, worker: dict) -> None:
    for index, existing in enumerate(ledger["workers"]):
        same_task = worker.get("start_task_id") and (
            existing.get("start_task_id") == worker["start_task_id"]
        )
        same_conv = worker.get("conversation_id") and (
            existing.get("conversation_id") == worker["conversation_id"]
        )
        if same_task or same_conv:
            existing.update(worker)
            ledger["workers"][index] = existing
            return
    ledger["workers"].append(worker)


# ---------------------------------------------------------------- commands


def branch_for(issue: str, slug: str) -> str:
    clean = "".join(c if c.isalnum() else "-" for c in slug.lower())
    clean = "-".join(part for part in clean.split("-") if part)[:48] or "work"
    return f"issue/{issue}-{clean}"


def worker_prompt(repo: str, issue: str, branch: str, base: str) -> str:
    """A self-contained brief: a worker cannot see the coordinator's history."""
    return f"""Implement GitHub issue #{issue} in {repo}.

Required branch: {branch}
Base branch: {base}

Workflow:
1. Read AGENTS.md and any repository-specific instructions.
2. Inspect the issue, the relevant implementation, the tests, and the current Git state.
3. Create and switch to `{branch}` from `origin/{base}` if it does not already exist.
   Run `git rev-parse --abbrev-ref HEAD` and confirm it equals `{branch}`.
   If you cannot establish that branch, stop and report why. Do not edit files.
4. Implement only this issue's requirements. Do not touch unrelated code.
5. Add or update tests and run the relevant verification commands.
6. Review `git diff` for unrelated changes, regressions, and accidental secrets.
7. Commit and push only `{branch}`. Open a pull request against `{base}` without the
   draft flag (`gh pr create --base {base} --head {branch} ...`): the advisory review
   skips drafts and `ready_for_review` does not re-trigger it.

Constraints:
- Do not merge the pull request. Do not push to `{base}`. Do not force-push.
- Do not open the pull request as a draft.
- Do not work on any other issue.

Final report: summary, changed files, branch, commit SHA, test commands and results,
PR link, and unresolved risks."""


def worktree_prompt(repo: str, issue: str, branch: str, base: str, worktree: str) -> str:
    """Brief for a worker sharing a sandbox with other workers.

    The worktree is already checked out on `branch`, so the worker must stay in
    it. `cd` is only an instruction, so the brief repeats it and asks the worker
    to prove it obeyed.
    """
    return f"""Implement GitHub issue #{issue} in {repo}.

Your working directory for this entire task: `{worktree}`
Your branch: `{branch}` (already checked out in that worktree)
Base branch: `{base}`

First action, always: `cd {worktree}`.
This sandbox is shared with other workers. Any command you run outside
`{worktree}` will corrupt another worker's work. Never run git commands against
another directory.

Workflow:
1. `cd {worktree}` and confirm with `pwd` and `git rev-parse --abbrev-ref HEAD`.
   It must print `{worktree}` and `{branch}`. If either differs, stop and report.
2. Read AGENTS.md and any repository-specific instructions.
3. Inspect the issue, the relevant implementation, the tests, and the current Git state.
4. Implement only this issue's requirements. Do not touch unrelated code.
5. Add or update tests and run the relevant verification commands.
6. Review `git diff` for unrelated changes, regressions, and accidental secrets.
7. Commit and push only `{branch}`. Open a pull request against `{base}` without the
   draft flag (`gh pr create --base {base} --head {branch} ...`): the advisory review
   skips drafts and `ready_for_review` does not re-trigger it.

Constraints:
- Do not merge the pull request. Do not push to `{base}`. Do not force-push.
- Do not open the pull request as a draft.
- Do not work on any other issue. Do not run `git checkout` on `{base}`.
- Do not touch any path outside `{worktree}`.

Final report: summary, changed files, branch, commit SHA, test commands and results,
PR link, and unresolved risks."""


def in_flight(ledger: dict) -> list[dict]:
    """Provisioned workers that still occupy a slot.

    A launch that never provisioned has no sandbox to review or delete, so it
    must not consume a slot: counting those would deadlock the ledger after a
    few quota failures, with nothing addressable to clear. Failed launches are
    guarded by the quota pre-check instead.
    """
    return [
        w for w in ledger["workers"] if w.get("conversation_id") and not w.get("deleted")
    ]


def check_quota(need: int) -> dict:
    """Refuse a dispatch the account cannot pay for.

    The launch endpoint accepts a request it will later fail, so asking first
    is the only way to fail cleanly instead of burning a start task. A rejected
    credential and an unavailable endpoint both leave the quota unknown, but
    only the former means the key itself is dead, so the caller can tell them
    apart instead of treating every probe failure as "try again later".
    """
    try:
        status = request("GET", "/api/quota/status")
    except ApiError as exc:
        return {
            "checked": False,
            "auth_failed": exc.status in (401, 403),
            "reason": f"quota status unreadable: {exc}",
        }
    except ValueError as exc:
        # A 200 carrying HTML instead of JSON is still an unreadable endpoint.
        return {
            "checked": False,
            "auth_failed": False,
            "reason": f"quota status was not JSON: {exc}",
        }
    if not isinstance(status, dict) or "remaining" not in status:
        return {
            "checked": False,
            "auth_failed": False,
            "reason": "quota status did not report a remaining count",
        }
    remaining = status.get("remaining")
    return {
        "checked": True,
        "auth_failed": False,
        "remaining": remaining,
        "daily_limit": status.get("daily_limit"),
        "used_today": status.get("used_today"),
        "reset_at": status.get("reset_at"),
        "sufficient": isinstance(remaining, int) and remaining >= need,
    }


# ------------------------------------------------------------- shared sandbox
#
# The daily cap counts *sandboxes*, not conversations. Attaching a conversation
# to an existing sandbox is free, so when quota is gone the fleet can still run
# by sharing one sandbox. Isolation then comes from git worktrees instead of
# from separate containers.


def list_sandboxes(status: str | None = None) -> list[dict]:
    try:
        body = request("GET", "/api/v1/sandboxes/search?limit=100")
    except ApiError as exc:
        raise ApiError(exc.status, exc.path, exc.detail) from None
    rows = items_of(body)
    if status:
        rows = [row for row in rows if row.get("status") == status]
    return rows


def sandbox_info(sandbox_id: str) -> dict:
    body = request("GET", f"/api/v1/sandboxes?id={urllib.parse.quote(sandbox_id)}")
    rows = items_of(body)
    if not rows:
        die(f"sandbox {sandbox_id} not found", 3)
    return rows[0]


def resume_sandbox(sandbox_id: str, timeout: int = 120, interval: int = 5) -> dict:
    """Resume works even at zero quota — the escape hatch when the cap is hit."""
    try:
        request("POST", f"/api/v1/sandboxes/{urllib.parse.quote(sandbox_id)}/resume")
    except ApiError as exc:
        die(f"could not resume sandbox {sandbox_id}: {exc}", 9)

    deadline = time.time() + timeout
    while time.time() < deadline:
        info = sandbox_info(sandbox_id)
        if info.get("status") == "RUNNING":
            return info
        if info.get("status") in ("ERROR", "MISSING"):
            die(f"sandbox {sandbox_id} entered {info['status']} while resuming", 9)
        time.sleep(interval)
    die(f"sandbox {sandbox_id} did not reach RUNNING within {timeout}s", 9)


def usable_sandbox(preferred: str | None = None) -> dict:
    """Return a RUNNING sandbox, resuming a paused one if nothing is live.

    Costs no quota: `resume` does not create a sandbox.
    """
    if preferred:
        info = sandbox_info(preferred)
        if info.get("status") == "RUNNING":
            return info
        return resume_sandbox(preferred)

    running = list_sandboxes("RUNNING")
    if running:
        return running[0]

    paused = list_sandboxes("PAUSED")
    if not paused:
        die(
            "no RUNNING or PAUSED sandbox to share and quota is exhausted. "
            "Wait for the daily reset, or start one sandbox once quota returns.",
            9,
        )
    return resume_sandbox(paused[0]["id"])


def agent_endpoint(sandbox: dict) -> tuple[str, str]:
    """Resolve the sandbox's agent-server URL and its session key."""
    urls = sandbox.get("exposed_urls") or []
    url = next((u.get("url") for u in urls if u.get("name") == "AGENT_SERVER"), None)
    key = sandbox.get("session_api_key")
    if not url or not key:
        die(f"sandbox {sandbox.get('id')} has no AGENT_SERVER endpoint yet", 9)
    return url.rstrip("/"), key


def agent_bash(sandbox: dict, command: str, timeout: int = 120) -> dict:
    """Run bash inside a sandbox through its agent-server."""
    url, key = agent_endpoint(sandbox)
    req = urllib.request.Request(
        f"{url}/api/bash/execute_bash_command",
        data=json.dumps({"command": command, "timeout": timeout}).encode(),
        method="POST",
    )
    req.add_header("X-Session-API-Key", key)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout + 30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise ApiError(exc.code, "/api/bash/execute_bash_command", exc.read().decode()[:300]) from None
    except urllib.error.URLError as exc:
        raise ApiError(0, "/api/bash/execute_bash_command", f"unreachable: {exc.reason}") from None


def worktree_root() -> str:
    return os.environ.get("FLEET_WORKTREE_ROOT", "/workspace/fleet-worktrees")


def prepare_worktree(sandbox: dict, repo: str, branch: str, base: str) -> dict:
    """Create an isolated checkout of `branch` inside the shared sandbox.

    Falls back to a fresh clone when the repo is not already present, so the
    fleet works for any repository rather than only the sandbox's default one.
    """
    root = worktree_root()
    project = repo.split("/")[-1]
    path = f"{root}/{project}-{branch.replace('/', '-')}"

    script = f"""set -e
BASE_REPO=""
for candidate in /workspace/*/; do
  if [ -d "$candidate/.git" ]; then
    url=$(git -C "$candidate" config --get remote.origin.url 2>/dev/null || true)
    case "$url" in *{shlex.quote(project)}*) BASE_REPO="$candidate"; break;; esac
  fi
done
if [ -z "$BASE_REPO" ]; then
  mkdir -p /workspace/_fleet_repos
  BASE_REPO="/workspace/_fleet_repos/{project}"
  if [ ! -d "$BASE_REPO/.git" ]; then
    git clone --depth 50 "${{FLEET_REPO_URL:-https://github.com/{repo}.git}}" "$BASE_REPO" >/dev/null 2>&1
  fi
fi
git -C "$BASE_REPO" fetch --all --quiet 2>/dev/null || true
mkdir -p {shlex.quote(root)}
if git -C "$BASE_REPO" worktree list --porcelain | grep -qx "worktree {path}"; then
  echo "EXISTING"
else
  git -C "$BASE_REPO" worktree add -B {shlex.quote(branch)} {shlex.quote(path)} {shlex.quote(base)} >/dev/null 2>&1
  echo "CREATED"
fi
echo "PATH={path}"
echo "BASE_REPO=$BASE_REPO"
echo "HEAD=$(git -C {shlex.quote(path)} rev-parse --abbrev-ref HEAD)"
"""
    result = agent_bash(sandbox, script)
    if result.get("exit_code") not in (0, None):
        raise ApiError(0, "worktree", (result.get("stderr") or "")[:300])
    stdout = (result.get("stdout") or "").strip()
    base_repo = ""
    for line in stdout.splitlines():
        if line.startswith("BASE_REPO="):
            base_repo = line.split("=", 1)[1].strip()
    return {"path": path, "base_repo": base_repo, "output": stdout}


def check_isolation(sandbox: dict, worktrees: list[dict]) -> dict:
    """Assert workers stayed in their worktrees and the shared checkout is untouched.

    `cd` into a worktree is an instruction, not an enforcement mechanism, so a
    worker that ignores it writes to the shared checkout. Both directions are
    checked: each worktree's own changes, and any stray change in the base repo.
    """
    if not worktrees:
        return {"checked": False, "reason": "no worktrees recorded"}

    lines = []
    for entry in worktrees:
        path = entry.get("worktree_path") or entry.get("path")
        if not path:
            continue
        lines.append(
            f'echo "WT {path}"; git -C {shlex.quote(path)} status --porcelain 2>&1 | head -20; '
            f'echo "HEAD $(git -C {shlex.quote(path)} rev-parse --abbrev-ref HEAD 2>/dev/null)"'
        )
    # The base repo is the shared checkout a careless worker would fall back to.
    bases = {
        (entry.get("base_repo") or "").rstrip("/")
        for entry in worktrees
        if entry.get("base_repo")
    }
    for base in sorted(b for b in bases if b):
        lines.append(f'echo "BASE {base}"; git -C {shlex.quote(base)} status --porcelain 2>&1 | head -20')

    result = agent_bash(sandbox, "\n".join(lines))
    stdout = result.get("stdout") or ""

    report = {"checked": True, "raw": stdout.strip(), "worktrees": [], "base_repos": []}
    current: dict | None = None
    kind = None
    for line in stdout.splitlines():
        if line.startswith("WT "):
            kind = "wt"
            current = {"path": line[3:].strip(), "dirty": [], "head": None}
            report["worktrees"].append(current)
        elif line.startswith("BASE "):
            kind = "base"
            current = {"path": line[5:].strip(), "dirty": []}
            report["base_repos"].append(current)
        elif line.startswith("HEAD ") and kind == "wt" and current:
            current["head"] = line[5:].strip()
        elif line.strip() and current is not None:
            current["dirty"].append(line)

    for entry in report["worktrees"]:
        entry["changed"] = bool(entry["dirty"])
    for entry in report["base_repos"]:
        entry["polluted"] = bool(entry["dirty"])

    leaks = [e["path"] for e in report["base_repos"] if e["polluted"]]
    untouched = [e["path"] for e in report["worktrees"] if not e["changed"]]
    report["base_repo_leaks"] = leaks
    report["untouched_worktrees"] = untouched
    report["isolated"] = not leaks
    return report



def cmd_dispatch(args) -> None:
    ledger = load_ledger()
    branch = args.branch or branch_for(str(args.issue), args.slug)

    # Guards run before the payload is built so a refusal costs nothing.
    active = in_flight(ledger)
    if not args.dry_run and len(active) >= args.max_workers:
        die(
            f"worker cap reached: {len(active)} in flight, --max-workers {args.max_workers}. "
            "Delete finished workers with `delete --conv <id>` to free slots.",
            7,
        )

    quota = check_quota(1)
    if not quota.get("checked"):
        allow_unknown = getattr(args, "allow_unknown_quota", False)
        if not allow_unknown:
            if quota.get("auth_failed"):
                die(
                    "quota probe failed authentication: "
                    f"{quota.get('reason')}. Check OPENHANDS_API_KEY.",
                    8,
                )
            die(
                f"quota could not be verified: {quota.get('reason')}. "
                "Pass --allow-unknown-quota to proceed without a verified quota.",
                8,
            )
        warning = (
            "quota could not be verified; proceeding because "
            "--allow-unknown-quota was given"
        )
        if quota.get("auth_failed"):
            warning += " (the probe failed authentication; check OPENHANDS_API_KEY)"
        print(json.dumps({"warning": warning, "quota": quota}), file=sys.stderr)
    quota_exhausted = bool(quota.get("checked") and not quota.get("sufficient"))

    # Fallback: share a sandbox when the daily sandbox cap is reached. Attaching
    # a conversation to an existing sandbox costs no quota; isolation then comes
    # from a git worktree per worker.
    fallback = args.fallback or quota_exhausted or bool(args.sandbox_id)
    if quota_exhausted and not args.fallback and not args.sandbox_id and not args.dry_run:
        print(
            json.dumps(
                {
                    "ok": False,
                    "note": "quota exhausted; switching to shared-sandbox fallback",
                    "quota": quota,
                }
            ),
            file=sys.stderr,
        )

    shared: dict | None = None
    worktree: dict | None = None
    if fallback:
        if args.dry_run:
            # Read-only preview: name a candidate without resuming anything.
            candidate = args.sandbox_id
            if not candidate:
                rows = list_sandboxes("RUNNING") or list_sandboxes("PAUSED")
                candidate = rows[0]["id"] if rows else None
            shared = {"id": candidate} if candidate else None
            worktree = {
                "path": f"{worktree_root()}/{args.repo.split('/')[-1]}-{branch.replace('/', '-')}",
                "output": "dry-run",
            }
        else:
            shared = usable_sandbox(args.sandbox_id)
            try:
                worktree = prepare_worktree(shared, args.repo, branch, args.base)
            except ApiError as exc:
                die(f"could not prepare worktree in sandbox {shared.get('id')}: {exc}", 10)

    prompt = (
        worktree_prompt(args.repo, str(args.issue), branch, args.base, worktree["path"])
        if fallback
        else worker_prompt(args.repo, str(args.issue), branch, args.base)
    )

    payload = {
        "initial_message": {
            "role": "user",
            "content": [{"type": "text", "text": prompt}],
            "run": True,
        },
        "title": f"issue #{args.issue}: {args.slug}",
        "trigger": "openhands_api",
    }
    if fallback:
        payload["sandbox_id"] = shared["id"]
    else:
        payload["selected_repository"] = args.repo
        payload["selected_branch"] = args.base

    if args.dry_run:
        print(
            json.dumps(
                {
                    "ok": True,
                    "dry_run": True,
                    "mode": "shared-sandbox" if fallback else "own-sandbox",
                    "branch": branch,
                    "sandbox_id": shared["id"] if fallback else None,
                    "worktree_path": worktree["path"] if fallback else None,
                    "guard": {
                        "in_flight": len(active),
                        "max_workers": args.max_workers,
                        "would_refuse": len(active) >= args.max_workers,
                        "quota": quota,
                    },
                    "payload": payload,
                },
                indent=2,
            )
        )
        return

    try:
        body = request("POST", "/api/v1/app-conversations", payload)
    except ApiError as exc:
        die(f"launch failed: {exc}", 4)

    task_id = (body or {}).get("id")
    worker = {
        "issue": args.issue,
        "slug": args.slug,
        "repo": args.repo,
        "branch": branch,
        "base": args.base,
        "mode": "shared-sandbox" if fallback else "own-sandbox",
        "worktree_path": worktree["path"] if fallback else None,
        "base_repo": worktree.get("base_repo") if fallback else None,
        "start_task_id": task_id,
        "conversation_id": (body or {}).get("app_conversation_id"),
        "sandbox_id": (body or {}).get("sandbox_id") or (shared["id"] if fallback else None),
        "status": (body or {}).get("status", "UNKNOWN"),
        "launched_at": now(),
    }

    # Attaching to a busy shared sandbox provisions slower than a fresh one.
    if args.wait is None:
        args.wait = 120 if fallback else 45

    # A launch is accepted before it is provisioned: quota and other failures
    # arrive as status ERROR with app_conversation_id null. Poll briefly so a
    # failed launch is never reported as a running worker.
    deadline = time.time() + args.wait
    while time.time() < deadline and not worker["conversation_id"]:
        if worker.get("status") in TERMINAL_START_STATES:
            break
        time.sleep(args.interval)
        refresh_worker(worker)

    upsert_worker(ledger, worker)
    save_ledger(ledger)

    ok = bool(worker.get("conversation_id")) and worker.get("status") not in TERMINAL_START_STATES
    result = {"ok": ok, "worker": worker}
    if not ok:
        result["error"] = worker.get("detail") or f"launch did not provision (status {worker.get('status')})"
    print(json.dumps(result, indent=2))
    if not ok:
        raise SystemExit(4)


def refresh_worker(worker: dict) -> dict:
    """Poll a start-task until the conversation id exists, then read live state."""
    task_id = worker.get("start_task_id")
    if task_id:
        try:
            body = request("GET", f"/api/v1/app-conversations/start-tasks?ids={task_id}")
            rows = items_of(body)
            if rows:
                row = rows[0]
                worker["status"] = row.get("status", worker.get("status"))
                worker["detail"] = row.get("detail")
                if row.get("app_conversation_id"):
                    worker["conversation_id"] = row["app_conversation_id"]
                if row.get("sandbox_id"):
                    worker["sandbox_id"] = row["sandbox_id"]
        except ApiError as exc:
            worker["status"] = worker.get("status", "UNKNOWN")
            worker["detail"] = str(exc)

    conv = worker.get("conversation_id")
    if conv:
        try:
            body = request("GET", f"/api/v1/app-conversations?ids={conv}")
            rows = items_of(body)
            if rows:
                row = rows[0]
                worker["sandbox_id"] = row.get("sandbox_id") or worker.get("sandbox_id")
                worker["conversation_status"] = row.get("status")
                worker["updated_at"] = row.get("updated_at")
        except ApiError as exc:
            worker["conversation_status"] = f"unreadable: {exc.status}"
    return worker


def cmd_status(args) -> None:
    ledger = load_ledger()
    if not ledger["workers"]:
        print(json.dumps({"ok": True, "workers": [], "note": "ledger is empty"}))
        return

    deadline = time.time() + args.timeout
    while True:
        for worker in ledger["workers"]:
            # A deleted worker has no start task or sandbox left to poll; asking
            # for it returns [null] and used to crash the whole status command.
            if worker.get("deleted"):
                continue
            if worker.get("status") not in TERMINAL_START_STATES:
                refresh_worker(worker)
        save_ledger(ledger)

        pending = [
            w
            for w in ledger["workers"]
            if not w.get("deleted") and w.get("status") not in TERMINAL_START_STATES
        ]
        if not args.wait or not pending or time.time() >= deadline:
            break
        time.sleep(args.interval)

    # Sandbox collisions defeat the whole point: report them explicitly.
    by_sandbox: dict[str, list[str]] = {}
    for worker in ledger["workers"]:
        sandbox = worker.get("sandbox_id")
        if sandbox:
            by_sandbox.setdefault(sandbox, []).append(worker.get("conversation_id") or "?")

    collisions = [
        {"sandbox_id": sandbox, "conversations": convs}
        for sandbox, convs in by_sandbox.items()
        if len(convs) > 1
    ]

    print(
        json.dumps(
            {
                "ok": True,
                "workers": ledger["workers"],
                "sandbox_collisions": collisions,
                "distinct_sandboxes": len(by_sandbox),
                "worker_count": len(ledger["workers"]),
            },
            indent=2,
        )
    )


HINTS = {
    422: " 422 usually means the conversation has no running sandbox yet, "
    "or its workspace is not a git repository.",
    404: " 404 means the conversation is not reachable: its sandbox is stopped, "
    "or the id is wrong.",
}


def cmd_diff(args) -> None:
    conv = args.conv
    changes_endpoint = f"/api/v1/app-conversations/{conv}/git/changes"

    if not args.path:
        try:
            body = request("GET", changes_endpoint)
        except ApiError as exc:
            die(f"diff unavailable: {exc}{HINTS.get(exc.status, '')}", 5)
        print(json.dumps({"ok": True, "conversation_id": conv, "changes": body}, indent=2))
        return

    query = f"path={urllib.parse.quote(args.path)}"
    if args.ref:
        query += f"&ref={urllib.parse.quote(args.ref)}"
    endpoint = f"/api/v1/app-conversations/{conv}/git/diff?{query}"

    try:
        body = request("GET", endpoint)
    except ApiError as exc:
        # git/diff has been observed returning 502 with an HTML error page while
        # git/changes answers fine. Degrade to the changeset listing, narrowed to
        # the requested path, rather than failing the review outright.
        if not (exc.status >= 500 or exc.status == 0):
            die(f"diff unavailable: {exc}{HINTS.get(exc.status, '')}", 5)
        try:
            changes = request("GET", changes_endpoint)
        except ApiError as fallback_exc:
            die(
                f"diff unavailable: {exc}; git/changes fallback also failed: "
                f"{fallback_exc}{HINTS.get(fallback_exc.status, '')}",
                5,
            )
        matched = [c for c in items_of(changes) if c.get("path") == args.path]
        print(
            json.dumps(
                {
                    "ok": True,
                    "conversation_id": conv,
                    "changes": matched,
                    "degraded": True,
                    "degraded_reason": (
                        f"git/diff returned {exc.status}; served the git/changes listing "
                        f"filtered to {args.path!r}. File contents are unavailable — read "
                        "the patch from the worker's pull request instead."
                    ),
                    "all_changes": items_of(changes),
                },
                indent=2,
            )
        )
        return

    print(json.dumps({"ok": True, "conversation_id": conv, "changes": body}, indent=2))


def cmd_followup(args) -> None:
    # Resume a paused sandbox first: send-message returns 409 while it is PAUSED.
    row = conversation_row(args.conv)
    sandbox_id = row.get("sandbox_id")
    if sandbox_id and sandbox_info(sandbox_id).get("status") == "PAUSED":
        resume_sandbox(sandbox_id)
        row = conversation_row(args.conv)

    # A busy worker should queue the message; an idle one must start a turn.
    busy = row.get("execution_status") == "running"
    payload = {
        "role": "user",
        "content": [{"type": "text", "text": args.message}],
        "run": args.run or not busy,
    }
    try:
        body = request(
            "POST",
            f"/api/v1/app-conversations/{args.conv}/send-message",
            payload,
            timeout=args.timeout,
        )
    except ApiError as exc:
        if exc.status == 0:
            die(
                "send-message did not answer in time. A busy worker can hold the "
                "request open; queue the message instead with "
                f"POST /api/v1/conversations/{args.conv}/pending-messages.",
                6,
            )
        die(f"followup failed: {exc}", 6)

    # `run` is advisory: confirm the loop actually started, and start it if not.
    status = "running" if busy else start_conversation(args.conv)
    print(
        json.dumps(
            {
                "ok": True,
                "conversation_id": args.conv,
                "run": payload["run"],
                "execution_status": status,
                "response": body,
            },
            indent=2,
        )
    )


def cmd_delete(args) -> None:
    ledger = load_ledger()
    targets = (
        [w.get("conversation_id") for w in ledger["workers"] if w.get("conversation_id")]
        if args.all
        else [args.conv]
    )
    if not targets:
        die("nothing to delete", 3)

    results = []
    for conv in targets:
        try:
            request("DELETE", f"/api/v1/app-conversations/{conv}")
            results.append({"conversation_id": conv, "deleted": True})
            for worker in ledger["workers"]:
                if worker.get("conversation_id") == conv:
                    worker["deleted"] = True
                    worker["deleted_at"] = now()
        except ApiError as exc:
            results.append({"conversation_id": conv, "deleted": False, "error": str(exc)})

    if args.all:
        ledger["workers"] = [
            w for w in ledger["workers"] if w.get("conversation_id") not in targets
        ]
    save_ledger(ledger)
    print(json.dumps({"ok": True, "results": results, "in_flight": len(in_flight(ledger))}, indent=2))


def cmd_list(args) -> None:
    body = request("GET", f"/api/v1/app-conversations/search?limit={args.limit}")
    rows = [
        {
            "conversation_id": row.get("id"),
            "title": (row.get("title") or "")[:70],
            "sandbox_id": row.get("sandbox_id"),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
        }
        for row in items_of(body)
    ]
    print(json.dumps({"ok": True, "count": len(rows), "conversations": rows}, indent=2))


def cmd_sandboxes(args) -> None:
    rows = list_sandboxes(args.status)
    print(
        json.dumps(
            {
                "ok": True,
                "count": len(rows),
                "sandboxes": [
                    {
                        "sandbox_id": row.get("id"),
                        "status": row.get("status"),
                        "created_at": row.get("created_at"),
                    }
                    for row in rows
                ],
            },
            indent=2,
        )
    )


def cmd_verify_isolation(args) -> None:
    """Check that workers stayed inside their worktrees."""
    ledger = load_ledger()
    workers = ledger["workers"]
    if args.conv:
        workers = [w for w in workers if w.get("conversation_id") == args.conv]
        if not workers:
            die(f"no worker matching {args.conv} in ledger", 3)

    shared = [w for w in workers if w.get("mode") == "shared-sandbox"]
    if not shared:
        die("no shared-sandbox workers in the ledger; nothing to verify", 3)

    sandbox_id = shared[0].get("sandbox_id")
    sandbox = sandbox_info(sandbox_id)
    report = check_isolation(sandbox, shared)
    report["sandbox_id"] = sandbox_id
    report["ok"] = report.get("isolated", False)
    print(json.dumps(report, indent=2))
    if not report["ok"]:
        raise SystemExit(11)


def cmd_readiness(args) -> None:
    """Gate an issue on its triage block, reading the body from a file or stdin."""
    if args.body:
        source = Path(args.body).expanduser()
        try:
            body = source.read_text()
        except OSError as exc:
            die(f"cannot read {source}: {exc}", 2)
    else:
        body = sys.stdin.read()

    result = readiness(body)
    print(json.dumps({"ok": True, **result}, indent=2))
    # Exit 1 means the issue is unspecified from both sources. Written criteria
    # count as specified, so this is the only case that blocks dispatch.
    raise SystemExit(0 if result["ready"] else 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    dispatch = sub.add_parser("dispatch", help="launch one worker conversation")
    dispatch.add_argument("--repo", required=True, help="owner/name")
    dispatch.add_argument("--issue", required=True, help="issue number")
    dispatch.add_argument("--slug", required=True, help="short description for the branch")
    dispatch.add_argument("--base", default="main")
    dispatch.add_argument("--branch", help="override the generated issue/<n>-<slug>")
    dispatch.add_argument("--dry-run", action="store_true", help="print payload, launch nothing")
    dispatch.add_argument(
        "--max-workers",
        type=int,
        default=4,
        help="refuse to launch when this many provisioned workers are in flight (default 4)",
    )
    dispatch.add_argument(
        "--wait",
        type=int,
        default=None,
        help="seconds to wait for provisioning (default 45, or 120 in fallback mode)",
    )
    dispatch.add_argument("--interval", type=int, default=5)
    dispatch.add_argument(
        "--fallback",
        action="store_true",
        help="share one existing sandbox instead of creating one (costs no quota)",
    )
    dispatch.add_argument(
        "--sandbox-id",
        help="pin the worker to this sandbox; implies --fallback and resumes it if paused",
    )
    dispatch.add_argument(
        "--allow-unknown-quota",
        action="store_true",
        help="proceed when the quota probe fails (5xx, timeout, unreachable host, or a "
        "rejected credential) instead of refusing with exit 8",
    )
    dispatch.set_defaults(func=cmd_dispatch)

    status = sub.add_parser("status", help="refresh every worker in the ledger")
    status.add_argument("--wait", action="store_true", help="poll until all reach a terminal state")
    status.add_argument("--timeout", type=int, default=1800)
    status.add_argument("--interval", type=int, default=15)
    status.set_defaults(func=cmd_status)

    diff = sub.add_parser("diff", help="read a worker's changes over HTTP")
    diff.add_argument("--conv", required=True)
    diff.add_argument("--path", help="diff one file instead of the whole changeset")
    diff.add_argument("--ref", help="optional git ref to diff against")
    diff.set_defaults(func=cmd_diff)

    followup = sub.add_parser("followup", help="send a message to a worker")
    followup.add_argument("--conv", required=True)
    followup.add_argument("--message", required=True)
    followup.add_argument(
        "--run",
        action="store_true",
        help="run the agent after sending (automatic when the worker is idle)",
    )
    followup.add_argument("--timeout", type=int, default=30)
    followup.set_defaults(func=cmd_followup)

    delete = sub.add_parser("delete", help="delete worker conversations")
    group = delete.add_mutually_exclusive_group(required=True)
    group.add_argument("--conv")
    group.add_argument("--all", action="store_true")
    delete.set_defaults(func=cmd_delete)

    listing = sub.add_parser("list", help="list recent conversations in the account")
    listing.add_argument("--limit", type=int, default=20)
    listing.set_defaults(func=cmd_list)

    sandboxes = sub.add_parser("sandboxes", help="list sandboxes available to share")
    sandboxes.add_argument("--status", help="filter by status, e.g. RUNNING or PAUSED")
    sandboxes.set_defaults(func=cmd_sandboxes)

    verify = sub.add_parser("verify-isolation", help="assert workers stayed in their worktrees")
    verify.add_argument("--conv", help="check one worker instead of all shared-sandbox workers")
    verify.set_defaults(func=cmd_verify_isolation)

    gate = sub.add_parser(
        "readiness",
        help="report whether an issue is specified enough to dispatch (0 yes, 1 no)",
    )
    gate.add_argument("--body", help="file holding the issue body; omit to read stdin")
    gate.set_defaults(func=cmd_readiness)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
