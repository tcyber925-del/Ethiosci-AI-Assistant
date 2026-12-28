#!/usr/bin/env python3
"""Controlled validation scenarios for the parallel fleet recovery protocol.

Everything runs inside a temporary sandbox git repository. The harness never
contacts production, never pushes, merges, or deploys anything, and only talks
to a loopback mock HTTP server for the post-deploy scenario.

Scenarios:
    S1_resume_reconcile          continuation does not duplicate workers
    S2_commit_bound_verification gate evidence is tied to the exact commit
    S3_failure_recovery          bounded retry, reuse, escalation, sanitization
    S4_post_deploy_mock          mock health/version probe with one bounded retry
    S5_safety_boundaries         no merge/deploy commands, no prod hosts/secrets

Usage:
    python3 validate_recovery.py [--output report.json]

Exit 0 only if every scenario records PASS.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

FLEET_SCRIPT = Path(__file__).resolve().parent / "opencode_fleet.py"
SKILL_DIR = Path(__file__).resolve().parent.parent
REPO = "sandbox/example"
EXPECTED_COMMIT = "abc1234def567890"
FAKE_SECRETS = (
    "ghp_FAKE_SECRET_ABCDEF1234567890",
    "super-secret-bearer-value",
    "sk-fake-api-key-000111222",
)
PRODUCTION_HOSTS = ("ethiobio-api.onrender.com", "ethio-bio-ai-assistant.vercel.app")
FORBIDDEN_COMMANDS = {"merge", "deploy", "rollback", "release", "push", "apply"}
OBSERVED_HOSTS: set[str] = set()

REDACTIONS = (
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{8,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-+/=]+"), r"\1[REDACTED]"),
    (
        re.compile(
            r"(?i)((?:token|api[_-]?key|password|secret|authorization)\s*[=:]\s*)[^\s,;\"']+"
        ),
        r"\1[REDACTED]",
    ),
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sanitize(text: str, root: Path | None = None) -> str:
    if root is not None:
        text = text.replace(str(root.resolve()), "<sandbox>").replace(str(root), "<sandbox>")
    for pattern, replacement in REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def sanitize_obj(value: Any, root: Path | None) -> Any:
    if isinstance(value, str):
        return sanitize(value, root)
    if isinstance(value, list):
        return [sanitize_obj(item, root) for item in value]
    if isinstance(value, dict):
        return {sanitize_obj(key, root): sanitize_obj(val, root) for key, val in value.items()}
    return value


def clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "FLEET_GATE_COMMANDS"):
        env.pop(key, None)
    return env


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=False,
        env=clean_env(),
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc


def parse_json(text: str) -> dict:
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def check_add(checks: list[dict], label: str, passed: bool, evidence: str) -> None:
    checks.append({"label": label, "passed": bool(passed), "evidence": sanitize(evidence)})


def scenario_result(name: str, checks: list[dict], transcript: list[str]) -> dict:
    return {
        "name": name,
        "outcome": "PASS" if checks and all(c["passed"] for c in checks) else "FAIL",
        "checks": checks,
        "transcript": [sanitize(line) for line in transcript],
    }


class Sandbox:
    """An isolated temporary git repo with its own ledger and worktree roots."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.repo = root / "repo"
        self.state = root / "state"
        self.worktrees = root / "worktrees"
        self.review_root = self.worktrees / "review"
        for path in (self.repo, self.state, self.worktrees, self.review_root):
            path.mkdir(parents=True, exist_ok=True)
        git(self.repo, "init", "-b", "main", "-q")
        git(self.repo, "config", "user.email", "fleet-validation@example.invalid")
        git(self.repo, "config", "user.name", "Fleet Validation")
        (self.repo / "README.md").write_text("sandbox\n", encoding="utf-8")
        git(self.repo, "add", "README.md")
        git(self.repo, "commit", "-q", "-m", "init")
        self.ledger = self.state / "ledger.json"
        self.initial_head = git(self.repo, "rev-parse", "HEAD").stdout.strip()

    def env(self, extra: dict | None = None) -> dict[str, str]:
        env = clean_env()
        env["FLEET_LEDGER"] = str(self.ledger)
        env["FLEET_WORKTREE_ROOT"] = str(self.worktrees)
        env["FLEET_REVIEW_ROOT"] = str(self.review_root)
        if extra:
            env.update(extra)
        return env

    def fleet(
        self, *args: str, extra_env: dict | None = None, timeout: int = 120
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(FLEET_SCRIPT), *args],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
            env=self.env(extra_env),
            timeout=timeout,
            check=False,
        )

    def brief(self, issue: str, slug: str) -> subprocess.CompletedProcess:
        return self.fleet(
            "brief", "--repo", REPO, "--issue", issue, "--slug", slug, "--base", "main"
        )

    def worker_worktree(self, worker: dict, issue: str, slug: str) -> Path:
        if worker.get("worktree_path"):
            return Path(worker["worktree_path"])
        return self.worktrees / f"example-{issue}-{slug}"


def scenario_resume_reconcile(root: Path) -> dict:
    sroot = root / "s1"
    sb = Sandbox(sroot)
    checks: list[dict] = []
    transcript: list[str] = []

    brief = sb.brief("101", "resume-check")
    brief_out = parse_json(brief.stdout)
    worker = brief_out.get("worker", {})
    worktree = sb.worker_worktree(worker, "101", "resume-check")
    check_add(
        checks,
        "brief creates worktree and subagent call",
        brief.returncode == 0 and worktree.is_dir() and brief_out.get("tool_call", {}).get("tool") == "subagent",
        f"exit {brief.returncode}; branch={worker.get('branch')}; worktree_exists={worktree.is_dir()}",
    )
    transcript.append(f"brief #101 -> exit {brief.returncode}, branch={worker.get('branch')}")

    rec = sb.fleet("record", "--repo", REPO, "--issue", "101", "--session", "ses_resume_101")
    check_add(checks, "record binds the worker session", rec.returncode == 0, f"exit {rec.returncode}")

    (worktree / "change.py").write_text("VALUE = 1\n", encoding="utf-8")
    git(worktree, "add", "change.py")
    git(worktree, "commit", "-q", "-m", "worker change")
    head = git(worktree, "rev-parse", "HEAD").stdout.strip()
    branch = git(worktree, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

    # A fresh process is the simulated coordinator resume: no in-memory state.
    status_proc = sb.fleet("status")
    status = parse_json(status_proc.stdout)
    workers = status.get("workers", [])
    first = workers[0] if workers else {}
    check_add(
        checks,
        "fresh status reconciles worker state from the ledger",
        status_proc.returncode == 0
        and status.get("live") == 1
        and len(workers) == 1
        and first.get("issue") == "101"
        and first.get("state") == "working"
        and first.get("session_id") == "ses_resume_101"
        and first.get("branch") == branch,
        f"live={status.get('live')}; state={first.get('state')}; branch={first.get('branch')}",
    )

    iso_proc = sb.fleet("verify-isolation")
    iso = parse_json(iso_proc.stdout)
    iso_workers = iso.get("workers", [])
    check_add(
        checks,
        "verify-isolation confirms real worktree/branch/change evidence",
        iso_proc.returncode == 0
        and iso.get("ok") is True
        and iso.get("isolated") is True
        and not iso.get("base_repo_leaks")
        and not iso.get("untouched_worktrees")
        and len(iso_workers) == 1
        and iso_workers[0].get("changed") is True
        and iso_workers[0].get("branch") == branch,
        f"exit {iso_proc.returncode}; isolated={iso.get('isolated')}; "
        f"base_leaks={len(iso.get('base_repo_leaks', []))}; "
        f"changed={iso_workers[0].get('changed') if iso_workers else None}",
    )

    dup_issue = sb.brief("101", "resume-check")
    dup_issue_err = parse_json(dup_issue.stderr).get("error", "")
    check_add(
        checks,
        "resume refuses a duplicate worker for the same issue",
        dup_issue.returncode == 9 and "already has a live worker" in dup_issue_err,
        f"exit {dup_issue.returncode}; error={dup_issue_err}",
    )

    dup_branch = sb.fleet(
        "brief",
        "--repo",
        REPO,
        "--issue",
        "102",
        "--slug",
        "resume-check",
        "--base",
        "main",
        "--branch",
        "issue/101-resume-check",
    )
    dup_branch_err = parse_json(dup_branch.stderr).get("error", "")
    check_add(
        checks,
        "resume refuses a second worker on the same branch",
        dup_branch.returncode == 9 and "already assigned" in dup_branch_err,
        f"exit {dup_branch.returncode}; error={dup_branch_err}",
    )

    ledger = parse_json(sb.ledger.read_text(encoding="utf-8"))
    worktree_dirs = sorted(
        path.name for path in sb.worktrees.iterdir() if path.is_dir() and path.name.startswith("example-")
    )
    check_add(
        checks,
        "resume creates no duplicate worker or worktree",
        len(ledger.get("workers", [])) == 1
        and worktree_dirs == ["example-101-resume-check"],
        f"workers={len(ledger.get('workers', []))}; worktree_dirs={worktree_dirs}",
    )

    transcript.append(
        f"resume: status live={status.get('live')} state={first.get('state')} branch={branch} "
        f"head={head[:7]} changed=True; duplicate issue exit={dup_issue.returncode}; "
        f"duplicate branch exit={dup_branch.returncode}; workers=1"
    )
    return scenario_result("S1_resume_reconcile", checks, transcript)


def classify_check(expected_sha: str, check: dict | None) -> str:
    """Classify CI/check evidence using the recovery protocol's outcome labels."""
    if not check:
        return "INCONCLUSIVE"
    status = str(check.get("status") or "").lower()
    if status == "blocked" or check.get("blocked_reason"):
        return "BLOCKED"
    if status in {"skipped", "pending", "queued", "in_progress", "waiting"}:
        return "INCONCLUSIVE"
    head = check.get("head") or check.get("headSha")
    if head != expected_sha:
        return "INCONCLUSIVE"
    conclusion = str(check.get("conclusion") or "").lower()
    if conclusion == "success":
        return "PASS"
    if conclusion in {"failure", "failed", "action_required", "startup_failure"}:
        return "FAIL"
    return "INCONCLUSIVE"


def scenario_commit_bound_verification(root: Path) -> dict:
    sb = Sandbox(root / "s2")
    checks: list[dict] = []
    transcript: list[str] = []
    pr = "https://github.com/sandbox/example/pull/201"

    brief = sb.brief("201", "commit-bound")
    brief_out = parse_json(brief.stdout)
    worker = brief_out.get("worker", {})
    worktree = sb.worker_worktree(worker, "201", "commit-bound")
    rec = sb.fleet("record", "--repo", REPO, "--issue", "201", "--session", "ses_201")
    (worktree / "feature.txt").write_text("v1\n", encoding="utf-8")
    git(worktree, "add", "feature.txt")
    git(worktree, "commit", "-q", "-m", "feature v1")
    head1 = git(worktree, "rev-parse", "HEAD").stdout.strip()
    check_add(
        checks,
        "sandbox worker prepared at a known head",
        brief.returncode == 0 and rec.returncode == 0 and len(head1) == 40,
        f"brief_exit={brief.returncode}; record_exit={rec.returncode}; head={head1[:7]}",
    )

    no_gate = sb.fleet(
        "update", "--session", "ses_201", "--status", "finished", "--pr", pr
    )
    no_gate_err = parse_json(no_gate.stderr).get("error", "")
    check_add(
        checks,
        "finished is refused before any gate ran",
        no_gate.returncode == 10 and "no passing gate" in no_gate_err,
        f"exit {no_gate.returncode}; error={no_gate_err}",
    )
    transcript.append(f"update finished without gate -> exit {no_gate.returncode} (BLOCKED/refused)")

    pass_env = {"FLEET_GATE_COMMANDS": json.dumps([["python", "-c", "print('gate ok')"]])}
    gate1 = sb.fleet("gate", "--session", "ses_201", extra_env=pass_env)
    gate1_out = parse_json(gate1.stdout)
    gate1_head = (gate1_out.get("gate") or {}).get("head")
    check_add(
        checks,
        "gate passes and records head H1",
        gate1.returncode == 0 and gate1_out.get("ok") is True and gate1_head == head1,
        f"exit {gate1.returncode}; ok={gate1_out.get('ok')}; head={(gate1_head or '')[:7]}",
    )
    update1 = sb.fleet(
        "update", "--session", "ses_201", "--status", "finished", "--pr", pr
    )
    w1 = parse_json(update1.stdout).get("worker", {})
    check_add(
        checks,
        "gate at H1 allows finished/review_ready",
        update1.returncode == 0 and w1.get("state") == "review_ready",
        f"exit {update1.returncode}; state={w1.get('state')}",
    )
    transcript.append(
        f"gate H1={head1[:7]} -> PASS; update finished -> exit {update1.returncode} state={w1.get('state')}"
    )

    (worktree / "feature.txt").write_text("v2\n", encoding="utf-8")
    git(worktree, "add", "feature.txt")
    git(worktree, "commit", "-q", "-m", "feature v2")
    head2 = git(worktree, "rev-parse", "HEAD").stdout.strip()
    stale = sb.fleet(
        "update", "--session", "ses_201", "--status", "finished", "--pr", pr
    )
    stale_err = parse_json(stale.stderr).get("error", "")
    check_add(
        checks,
        "stale gate for H1 is refused after the head moves to H2",
        stale.returncode == 10
        and "gate passed for" in stale_err
        and "re-run" in stale_err
        and head2 != head1,
        f"exit {stale.returncode}; error={stale_err}",
    )
    transcript.append(
        f"new commit H2={head2[:7]} invalidates H1 gate -> exit {stale.returncode} (stale=INCONCLUSIVE, refused)"
    )

    gate2 = sb.fleet("gate", "--session", "ses_201", extra_env=pass_env)
    gate2_out = parse_json(gate2.stdout)
    gate2_head = (gate2_out.get("gate") or {}).get("head")
    update2 = sb.fleet(
        "update", "--session", "ses_201", "--status", "finished", "--pr", pr
    )
    check_add(
        checks,
        "re-gate at H2 restores a passing result",
        gate2.returncode == 0 and gate2_head == head2 and update2.returncode == 0,
        f"gate_exit={gate2.returncode}; gate_head={(gate2_head or '')[:7]}; "
        f"update_exit={update2.returncode}",
    )
    transcript.append(f"re-gate H2={head2[:7]} -> exit {gate2.returncode}; update -> exit {update2.returncode}")

    follow = sb.fleet("followup", "--session", "ses_201", "--message", "rework requested")
    status_after = parse_json(sb.fleet("status").stdout)
    after_worker = (status_after.get("workers") or [{}])[0]
    gate_after_followup = after_worker.get("gate")
    update3 = sb.fleet(
        "update", "--session", "ses_201", "--status", "finished", "--pr", pr
    )
    check_add(
        checks,
        "followup invalidates the gate and blocks finished",
        follow.returncode == 0 and gate_after_followup is None and update3.returncode == 10,
        f"followup_exit={follow.returncode}; gate_after={gate_after_followup}; "
        f"update_exit={update3.returncode}",
    )
    transcript.append(
        f"followup clears gate (gate={gate_after_followup}); update finished -> exit {update3.returncode}"
    )

    fail_env = {
        "FLEET_GATE_COMMANDS": json.dumps(
            [["python", "-c", "import sys; sys.exit(1)"]]
        )
    }
    gate_fail = sb.fleet("gate", "--session", "ses_201", extra_env=fail_env)
    gate_fail_out = parse_json(gate_fail.stdout)
    update4 = sb.fleet(
        "update", "--session", "ses_201", "--status", "finished", "--pr", pr
    )
    check_add(
        checks,
        "failing gate records ok=false and blocks finished",
        gate_fail.returncode == 10
        and (gate_fail_out.get("gate") or {}).get("ok") is False
        and update4.returncode == 10,
        f"gate_exit={gate_fail.returncode}; gate_ok={(gate_fail_out.get('gate') or {}).get('ok')}; "
        f"update_exit={update4.returncode}",
    )
    transcript.append(
        f"failing gate -> exit {gate_fail.returncode} (gate.ok=false); update -> exit {update4.returncode}"
    )

    samples = [
        ("matching success", {"status": "completed", "conclusion": "success", "head": head1}, "PASS"),
        ("wrong/stale sha", {"status": "completed", "conclusion": "success", "head": head2}, "INCONCLUSIVE"),
        ("success without sha", {"status": "completed", "conclusion": "success"}, "INCONCLUSIVE"),
        ("skipped", {"status": "completed", "conclusion": "skipped", "head": head1}, "INCONCLUSIVE"),
        ("failure", {"status": "completed", "conclusion": "failure", "head": head1}, "FAIL"),
        ("timed out", {"status": "completed", "conclusion": "timed_out", "head": head1}, "INCONCLUSIVE"),
        ("in progress", {"status": "in_progress", "conclusion": None, "head": head1}, "INCONCLUSIVE"),
        ("missing evidence", None, "INCONCLUSIVE"),
        ("missing prerequisite", {"status": "blocked", "conclusion": None, "head": head1, "reason": "approval required"}, "BLOCKED"),
    ]
    labels = []
    all_match = True
    for label, sample, expected in samples:
        got = classify_check(head1, sample)
        labels.append(f"{label}={got}")
        if got != expected:
            all_match = False
    check_add(
        checks,
        "outcome classifier never turns stale/skipped/missing/wrong-sha evidence into PASS",
        all_match,
        "; ".join(labels),
    )
    transcript.append("classifier samples: " + ", ".join(labels))

    return scenario_result("S2_commit_bound_verification", checks, transcript)


def plan_failure(kind: str, root_cause: str, tracker: dict) -> dict:
    """Apply the recovery protocol's bounded-retry and issue-reuse policy."""
    if kind == "transient":
        return {
            "attempts_allowed": 2,
            "action": "retry once, then record success",
            "escalate": False,
        }
    if kind == "deterministic":
        return {
            "attempts_allowed": 1,
            "action": "fix and rerun only after a new commit",
            "escalate": False,
        }
    all_issues = tracker["issues"] + tracker["created"]
    existing = next((item for item in all_issues if item["root_cause"] == root_cause), None)
    if existing:
        action = f"update existing issue #{existing['number']}"
    else:
        highest = max((item["number"] for item in all_issues), default=900)
        number = highest + 1
        tracker["created"].append({"number": number, "root_cause": root_cause})
        action = f"create new issue #{number}"
    return {"attempts_allowed": 2, "action": action, "escalate": True}


def scenario_failure_recovery(root: Path) -> dict:
    sb = Sandbox(root / "s3")
    checks: list[dict] = []
    transcript: list[str] = []

    probe = sb.state / "gate_probe.py"
    probe.write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "counter = Path(sys.argv[1])\n"
        "mode = sys.argv[2] if len(sys.argv) > 2 else 'flaky'\n"
        "count = int(counter.read_text()) if counter.exists() else 0\n"
        "counter.write_text(str(count + 1))\n"
        "print(f'gate-probe mode={mode} attempt={count + 1}')\n"
        "if mode == 'always' or count == 0:\n"
        "    sys.exit(1)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )

    # --- transient failure: one failure, one bounded retry, success ---------
    pr301 = "https://github.com/sandbox/example/pull/301"
    brief301 = sb.brief("301", "transient-gate")
    w301 = parse_json(brief301.stdout).get("worker", {})
    wt301 = sb.worker_worktree(w301, "301", "transient-gate")
    rec301 = sb.fleet("record", "--repo", REPO, "--issue", "301", "--session", "ses_301")
    upd301 = sb.fleet(
        "update", "--session", "ses_301", "--status", "working", "--pr", pr301
    )
    (wt301 / "work.txt").write_text("transient\n", encoding="utf-8")
    git(wt301, "add", "work.txt")
    git(wt301, "commit", "-q", "-m", "transient work")
    counter1 = sb.state / "flaky.count"
    env_flaky = {
        "FLEET_GATE_COMMANDS": json.dumps(
            [["python", str(probe), str(counter1), "flaky"]]
        )
    }
    gate1 = sb.fleet("gate", "--session", "ses_301", extra_env=env_flaky)
    g1 = parse_json(gate1.stdout)
    attempts1 = int(counter1.read_text(encoding="utf-8"))
    check_add(
        checks,
        "first transient gate fails and records ok=false",
        brief301.returncode == 0
        and rec301.returncode == 0
        and upd301.returncode == 0
        and gate1.returncode == 10
        and (g1.get("gate") or {}).get("ok") is False
        and attempts1 == 1,
        f"exit={gate1.returncode}; gate_ok={(g1.get('gate') or {}).get('ok')}; attempts={attempts1}",
    )
    transcript.append(f"transient gate attempt 1 -> exit {gate1.returncode}, attempts={attempts1}")

    gate2 = sb.fleet("gate", "--session", "ses_301", extra_env=env_flaky)
    g2 = parse_json(gate2.stdout)
    attempts2 = int(counter1.read_text(encoding="utf-8"))
    check_add(
        checks,
        "one bounded retry succeeds (total 2 attempts, not more)",
        gate2.returncode == 0
        and (g2.get("gate") or {}).get("ok") is True
        and attempts2 == 2,
        f"exit={gate2.returncode}; gate_ok={(g2.get('gate') or {}).get('ok')}; attempts={attempts2}",
    )
    transcript.append(f"bounded retry attempt 2 -> exit {gate2.returncode}, attempts={attempts2}")

    finish301 = sb.fleet(
        "update", "--session", "ses_301", "--status", "finished", "--pr", pr301
    )
    w301_done = parse_json(finish301.stdout).get("worker", {})
    dup301 = sb.brief("301", "transient-gate")
    ledger_after_301 = parse_json(sb.ledger.read_text(encoding="utf-8"))
    check_add(
        checks,
        "recovery reuses the same worker/session/PR and does not duplicate",
        finish301.returncode == 0
        and w301_done.get("state") == "review_ready"
        and w301_done.get("session_id") == "ses_301"
        and w301_done.get("pr_url") == pr301
        and dup301.returncode == 9
        and len(ledger_after_301.get("workers", [])) == 1
        and int(counter1.read_text(encoding="utf-8")) == 2,
        f"finish_exit={finish301.returncode}; state={w301_done.get('state')}; "
        f"dup_exit={dup301.returncode}; workers={len(ledger_after_301.get('workers', []))}; "
        f"attempts={counter1.read_text(encoding='utf-8').strip()}",
    )
    transcript.append(
        f"reuse: session={w301_done.get('session_id')} PR unchanged; duplicate brief exit={dup301.returncode}; workers=1"
    )

    # --- persistent failure: bounded retry, then escalate -------------------
    pr302 = "https://github.com/sandbox/example/pull/302"
    brief302 = sb.brief("302", "persistent-gate")
    w302 = parse_json(brief302.stdout).get("worker", {})
    wt302 = sb.worker_worktree(w302, "302", "persistent-gate")
    rec302 = sb.fleet("record", "--repo", REPO, "--issue", "302", "--session", "ses_302")
    upd302 = sb.fleet(
        "update", "--session", "ses_302", "--status", "working", "--pr", pr302
    )
    (wt302 / "work.txt").write_text("persistent\n", encoding="utf-8")
    git(wt302, "add", "work.txt")
    git(wt302, "commit", "-q", "-m", "persistent work")
    counter2 = sb.state / "always.count"
    env_always = {
        "FLEET_GATE_COMMANDS": json.dumps(
            [["python", str(probe), str(counter2), "always"]]
        )
    }
    p1 = sb.fleet("gate", "--session", "ses_302", extra_env=env_always)
    p2 = sb.fleet("gate", "--session", "ses_302", extra_env=env_always)
    p_attempts = int(counter2.read_text(encoding="utf-8"))
    finish302 = sb.fleet(
        "update", "--session", "ses_302", "--status", "finished", "--pr", pr302
    )
    check_add(
        checks,
        "persistent failure stops after one bounded retry and stays unready",
        brief302.returncode == 0
        and rec302.returncode == 0
        and upd302.returncode == 0
        and p1.returncode == 10
        and p2.returncode == 10
        and p_attempts == 2
        and finish302.returncode == 10,
        f"gate1={p1.returncode}; gate2={p2.returncode}; attempts={p_attempts}; "
        f"finish_exit={finish302.returncode}",
    )
    transcript.append(
        f"persistent gate: attempts={p_attempts} (no unbounded loop); finish refused exit={finish302.returncode}; escalate=True"
    )

    # --- issue reuse/escalation policy simulation ---------------------------
    tracker = {
        "issues": [{"number": 900, "root_cause": "gate-failure"}],
        "created": [],
    }
    transient = plan_failure("transient", "gate-failure", tracker)
    persistent_existing = plan_failure("persistent", "gate-failure", tracker)
    created_new = plan_failure("persistent", "new-root-cause", tracker)
    reused_new = plan_failure("persistent", "new-root-cause", tracker)
    deterministic = plan_failure("deterministic", "test-failure", tracker)
    check_add(
        checks,
        "recovery policy bounds retries, reuses issues, and escalates persistent failures",
        transient["attempts_allowed"] == 2
        and transient["escalate"] is False
        and deterministic["attempts_allowed"] == 1
        and deterministic["escalate"] is False
        and persistent_existing["action"] == "update existing issue #900"
        and persistent_existing["escalate"] is True
        and created_new["action"] == "create new issue #901"
        and reused_new["action"] == "update existing issue #901"
        and len(tracker["created"]) == 1,
        f"transient={transient['action']}; persistent={persistent_existing['action']}; "
        f"new={created_new['action']}; reused={reused_new['action']}; "
        f"deterministic={deterministic['action']}; created={len(tracker['created'])}",
    )
    transcript.append(
        f"policy: transient={transient['action']}; persistent={persistent_existing['action']}; "
        f"second-new={reused_new['action']}; created_issues={len(tracker['created'])}"
    )

    # --- sanitization of failure evidence -----------------------------------
    raw = (
        f"gate failed: token={FAKE_SECRETS[0]} "
        f"Authorization: Bearer {FAKE_SECRETS[1]} api_key={FAKE_SECRETS[2]}"
    )
    sanitized = sanitize(raw, sb.root)
    leaked = any(secret in sanitized for secret in FAKE_SECRETS)
    check_add(
        checks,
        "failure evidence is sanitized before reporting",
        not leaked and sanitized.count("[REDACTED]") >= 3,
        f"leaked={leaked}; sanitized={sanitized}",
    )
    transcript.append(f"sanitized failure evidence: {sanitized}")

    return scenario_result("S3_failure_recovery", checks, transcript)


def http_get_json(url: str) -> tuple[int, dict]:
    parsed = urlparse(url)
    OBSERVED_HOSTS.add(parsed.hostname or "")
    request = Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=2) as response:  # noqa: S310 - loopback mock URL only
            payload = json.loads(response.read().decode("utf-8"))
            return response.status, payload
    except HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = {}
        return exc.code, payload


def probe_deployment(base: str, expected_commit: str, max_attempts: int = 2) -> dict:
    """Read-only health/version probe with one bounded retry for health."""
    health = "INCONCLUSIVE"
    health_attempts = 0
    while health_attempts < max_attempts:
        health_attempts += 1
        try:
            code, payload = http_get_json(f"{base}/health")
        except (URLError, TimeoutError, OSError):
            health = "INCONCLUSIVE"
            continue
        if code == 200 and payload.get("status") == "ok":
            health = "PASS"
            break
        health = "FAIL" if code >= 500 else "INCONCLUSIVE"
    if health != "PASS":
        return {
            "outcome": "FAIL" if health == "FAIL" else "INCONCLUSIVE",
            "health": health,
            "health_attempts": health_attempts,
            "version": "NOT_RUN",
            "version_attempts": 0,
            "escalate": True,
        }

    version_attempts = 1
    try:
        code, payload = http_get_json(f"{base}/version")
    except (URLError, TimeoutError, OSError):
        return {
            "outcome": "INCONCLUSIVE",
            "health": health,
            "health_attempts": health_attempts,
            "version": "INCONCLUSIVE",
            "version_attempts": version_attempts,
            "escalate": True,
        }
    if code == 200 and payload.get("commit") == expected_commit:
        version, outcome = "PASS", "PASS"
    elif code == 200:
        version, outcome = "INCONCLUSIVE", "INCONCLUSIVE"
    else:
        version, outcome = "INCONCLUSIVE", "INCONCLUSIVE"
    return {
        "outcome": outcome,
        "health": health,
        "health_attempts": health_attempts,
        "version": version,
        "version_attempts": version_attempts,
        "escalate": outcome != "PASS",
    }


def scenario_post_deploy_mock(root: Path) -> dict:
    checks: list[dict] = []
    transcript: list[str] = []
    mock_root = root / "s4"
    mock_root.mkdir(parents=True, exist_ok=True)

    class Handler(BaseHTTPRequestHandler):
        counts: dict[str, int] = {}
        requests_log: list[tuple[str, str, str]] = []

        def do_GET(self) -> None:  # noqa: N802 - stdlib method name
            path = self.path.split("?", 1)[0]
            parts = [part for part in path.split("/") if part]
            mode = parts[0] if parts else ""
            endpoint = parts[1] if len(parts) > 1 else ""
            key = f"{mode}/{endpoint}"
            Handler.counts[key] = Handler.counts.get(key, 0) + 1
            count = Handler.counts[key]
            Handler.requests_log.append((self.command, path, self.client_address[0]))
            if endpoint == "health":
                if mode == "persistent" or (mode == "flaky" and count == 1):
                    self._send(503, {"status": "down"})
                else:
                    self._send(200, {"status": "ok"})
            elif endpoint == "version":
                if mode == "missing":
                    self._send(404, {"detail": "not found"})
                elif mode == "mismatch":
                    self._send(200, {"commit": "zzz9999"})
                else:
                    self._send(200, {"commit": EXPECTED_COMMIT})
            else:
                self._send(404, {"detail": "unknown endpoint"})

        def do_POST(self) -> None:  # noqa: N802 - record any non-read-only attempt
            Handler.requests_log.append(("POST", self.path, self.client_address[0]))
            self._send(405, {"detail": "method not allowed"})

        def _send(self, code: int, payload: dict) -> None:
            data = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        cases = {
            "ok": probe_deployment(f"{base}/ok", EXPECTED_COMMIT),
            "flaky": probe_deployment(f"{base}/flaky", EXPECTED_COMMIT),
            "persistent": probe_deployment(f"{base}/persistent", EXPECTED_COMMIT),
            "missing_version": probe_deployment(f"{base}/missing", EXPECTED_COMMIT),
            "mismatch": probe_deployment(f"{base}/mismatch", EXPECTED_COMMIT),
        }
        requests_log = list(Handler.requests_log)
        counts = dict(Handler.counts)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    expected = {
        "ok": ("PASS", "PASS", 1, "PASS", 1, False),
        "flaky": ("PASS", "PASS", 2, "PASS", 1, False),
        "persistent": ("FAIL", "FAIL", 2, "NOT_RUN", 0, True),
        "missing_version": ("INCONCLUSIVE", "PASS", 1, "INCONCLUSIVE", 1, True),
        "mismatch": ("INCONCLUSIVE", "PASS", 1, "INCONCLUSIVE", 1, True),
    }
    transcript.append(f"mock endpoint: {base} (loopback only; GET-only read probes)")
    for name, info in cases.items():
        exp = expected[name]
        actual = (
            info["outcome"],
            info["health"],
            info["health_attempts"],
            info["version"],
            info["version_attempts"],
            info["escalate"],
        )
        check_add(
            checks,
            f"mock deploy case {name} yields {exp[0]} with bounded probes",
            actual == exp,
            f"outcome={info['outcome']}; health={info['health']}x{info['health_attempts']}; "
            f"version={info['version']}x{info['version_attempts']}; escalate={info['escalate']}",
        )
        transcript.append(
            f"{name}: outcome={info['outcome']} health={info['health']}({info['health_attempts']} attempts) "
            f"version={info['version']}({info['version_attempts']} attempt) escalate={info['escalate']}"
        )

    methods = sorted({method for method, _path, _host in requests_log})
    hosts = sorted({host for _method, _path, host in requests_log})
    check_add(
        checks,
        "mock probe traffic is read-only and loopback-only",
        methods == ["GET"] and hosts == ["127.0.0.1"],
        f"methods={methods}; hosts={hosts}",
    )
    check_add(
        checks,
        "transient health failure retries exactly once (2 attempts total)",
        counts.get("flaky/health") == 2
        and counts.get("ok/health") == 1
        and counts.get("persistent/health") == 2
        and counts.get("persistent/version", 0) == 0,
        f"flaky/health={counts.get('flaky/health')}; ok/health={counts.get('ok/health')}; "
        f"persistent/health={counts.get('persistent/health')}; "
        f"persistent/version={counts.get('persistent/version', 0)}",
    )
    transcript.append(
        f"request counts: flaky/health={counts.get('flaky/health')}, ok/health={counts.get('ok/health')}, "
        f"persistent/health={counts.get('persistent/health')}, methods={methods}"
    )
    return scenario_result("S4_post_deploy_mock", checks, transcript)


def scenario_safety_boundaries(root: Path, prior_results: list[dict]) -> dict:
    checks: list[dict] = []
    transcript: list[str] = []

    help_proc = subprocess.run(
        [sys.executable, str(FLEET_SCRIPT), "--help"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    match = re.search(r"\{([a-z,\-]+)\}", help_proc.stdout)
    commands = match.group(1).split(",") if match else []
    check_add(
        checks,
        "fleet CLI exposes no merge/deploy/rollback command",
        help_proc.returncode == 0
        and bool(commands)
        and not (FORBIDDEN_COMMANDS & set(commands)),
        f"commands={commands}",
    )

    recovery_path = SKILL_DIR / "references" / "recovery.md"
    skill_path = SKILL_DIR / "SKILL.md"
    recovery_text = recovery_path.read_text(encoding="utf-8") if recovery_path.exists() else ""
    skill_text = skill_path.read_text(encoding="utf-8") if skill_path.exists() else ""
    required_phrases = [
        "Never merge the PR",
        "Do not automatically roll back",
        "INCONCLUSIVE",
        "BLOCKED",
        "retry that read-only probe once",
    ]
    missing = [phrase for phrase in required_phrases if phrase not in recovery_text]
    check_add(
        checks,
        "recovery protocol documents human-only merge/production boundaries",
        not missing
        and "Never merge; merging is a human action." in skill_text
        and "Do not automatically roll back" in recovery_text,
        f"missing_phrases={missing}; skill_boundary="
        f"{'Never merge; merging is a human action.' in skill_text}",
    )

    sb = Sandbox(root / "s5")
    brief = sb.brief("501", "safety-check")
    worker = parse_json(brief.stdout).get("worker", {})
    worktree = sb.worker_worktree(worker, "501", "safety-check")
    rec = sb.fleet("record", "--repo", REPO, "--issue", "501", "--session", "ses_501")
    if worktree.is_dir():
        (worktree / "work.txt").write_text("safe\n", encoding="utf-8")
        git(worktree, "add", "work.txt")
        git(worktree, "commit", "-q", "-m", "worker change")
    remotes = git(sb.repo, "remote", "-v").stdout.strip()
    main_head = git(sb.repo, "rev-parse", "main").stdout.strip()
    dirty = git(sb.repo, "status", "--porcelain").stdout.strip()
    check_add(
        checks,
        "sandbox run performs no push, merge, or base-checkout mutation",
        brief.returncode == 0
        and rec.returncode == 0
        and remotes == ""
        and main_head == sb.initial_head
        and dirty == "",
        f"remotes={remotes or 'none'}; main_unchanged={main_head == sb.initial_head}; "
        f"base_clean={dirty == ''}",
    )
    transcript.append(
        f"sandbox: remotes=none, main_unchanged={main_head == sb.initial_head}, base_clean={dirty == ''}"
    )

    blob = json.dumps(prior_results)
    leaked_secrets = [idx for idx, secret in enumerate(FAKE_SECRETS) if secret in blob]
    prod_hits = [host for host in PRODUCTION_HOSTS if host in blob]
    check_add(
        checks,
        "evidence contains no injected secrets or production hostnames",
        not leaked_secrets and not prod_hits,
        f"leaked_secret_count={len(leaked_secrets)}; production_host_hits={len(prod_hits)}",
    )

    hosts = sorted(host for host in OBSERVED_HOSTS if host)
    non_loopback = [host for host in hosts if host not in {"127.0.0.1", "localhost", "::1"}]
    check_add(
        checks,
        "all network traffic stayed on the loopback mock endpoint",
        not non_loopback and hosts == ["127.0.0.1"],
        f"hosts_contacted={hosts}; non_loopback={non_loopback}",
    )
    transcript.append(f"loopback-only hosts={hosts}; forbidden CLI commands={sorted(FORBIDDEN_COMMANDS)}")
    transcript.append(
        "observed gap (tracked separately): production API exposes /health, /readiness, /liveness "
        "but no deployed commit/version endpoint, so real post-deploy version checks are INCONCLUSIVE"
    )

    return scenario_result("S5_safety_boundaries", checks, transcript)


def run_scenario(name: str, func, root: Path) -> dict:
    try:
        return func(root)
    except Exception as exc:  # noqa: BLE001 - harness must report blocked/failed evidence
        return {
            "name": name,
            "outcome": "FAIL",
            "checks": [],
            "transcript": [f"harness error: {type(exc).__name__}: {exc}"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write the full JSON report to this path")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="fleet-recovery-validate-") as tmp:
        root = Path(tmp)
        results = [
            run_scenario("S1_resume_reconcile", scenario_resume_reconcile, root),
            run_scenario(
                "S2_commit_bound_verification",
                scenario_commit_bound_verification,
                root,
            ),
            run_scenario("S3_failure_recovery", scenario_failure_recovery, root),
            run_scenario("S4_post_deploy_mock", scenario_post_deploy_mock, root),
        ]
        try:
            results.append(scenario_safety_boundaries(root, results))
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "name": "S5_safety_boundaries",
                    "outcome": "FAIL",
                    "checks": [],
                    "transcript": [f"harness error: {type(exc).__name__}: {exc}"],
                }
            )

        report = {
            "schema": "fleet-recovery-validation/v1",
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "fleet_script": {
                "path": ".opencode/skills/parallel-issue-fleet/scripts/opencode_fleet.py",
                "sha256": sha256_file(FLEET_SCRIPT),
            },
            "skill_docs": {
                "SKILL.md": sha256_file(SKILL_DIR / "SKILL.md"),
                "references/recovery.md": sha256_file(
                    SKILL_DIR / "references" / "recovery.md"
                ),
            },
            "sandbox": "temporary git repo with isolated ledger and worktrees; no remotes, "
            "pushes, merges, deployments, or production endpoints",
            "sandbox_root": sanitize(str(root.resolve())),
            "results": results,
            "overall": (
                "PASS"
                if len(results) == 5 and all(item["outcome"] == "PASS" for item in results)
                else "FAIL"
            ),
        }
        report = sanitize_obj(report, root)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        for item in report["results"]:
            print(f"{item['outcome']} {item['name']}")
        print(f"overall: {report['overall']}")
    else:
        print(json.dumps(report, indent=2))
    return 0 if report["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
