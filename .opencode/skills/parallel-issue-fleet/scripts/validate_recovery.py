#!/usr/bin/env python3
"""Validation scenarios for the parallel fleet continuation/recovery protocol.

Everything runs inside a temporary sandbox git repository. The harness never
contacts production, never pushes, merges, or deploys anything, and its own
HTTP probes are restricted to a loopback mock server.

Evidence boundary (recorded per scenario in the JSON report):
    S1_resume_reconcile_cli              real opencode_fleet.py CLI behavior
    S2_commit_bound_verification_mixed   real CLI gate/update behavior plus a
                                         harness-local outcome-classifier table
    S3_failure_recovery_mixed            real CLI gate failures plus simulated
                                         retry, escalation, issue-reuse policy
                                         and a sanitizer self-test
    S4_deploy_probe_policy_simulation    simulated post-deploy probe policy
                                         against a loopback mock server; no
                                         opencode_fleet.py deploy/probe code
    S5_safety_boundaries                 real CLI help/sandbox checks, structural
                                         documentation checks, and report scans

The fleet CLI has no automatic retry loop, escalation planner, issue-reuse
policy, or deployment probe implementation. Those policies are exercised as
harness code and are explicitly labeled as simulations in the report.

Usage:
    python3 validate_recovery.py [--output report.json] [--scope {all,real-cli}]

Exit 0 only if every scenario records PASS (--scope all, the default) or the
real fleet CLI checks, real-CLI scenarios, and every fleet-CLI-executing
scenario (including mixed scenarios) pass (--scope real-cli).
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
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

FLEET_SCRIPT = Path(__file__).resolve().parent / "opencode_fleet.py"
SKILL_DIR = Path(__file__).resolve().parent.parent
REPO = "sandbox/example"
EXPECTED_COMMIT = "abc1234def567890"
# Obviously synthetic fixtures: never real credentials. Labels are safe to
# report; values must only ever appear in memory before sanitization.
SANITIZATION_FIXTURES = (
    ("classic_github_token", "ghp_EXAMPLE_FAKE_TOKEN_0000"),
    ("fine_grained_github_token", "github_pat_EXAMPLE_FAKE_TOKEN_0000"),
    ("provider_style_key", "sk-EXAMPLE_FAKE_PROVIDER_KEY_0000"),
    ("bearer_value", "EXAMPLE_FAKE_BEARER_VALUE_0000"),
    ("key_value_secret", "EXAMPLE_FAKE_API_KEY_0000"),
    ("quoted_password", "EXAMPLE_FAKE_QUOTED_PASSWORD_0000"),
    ("single_quoted_secret", "EXAMPLE_FAKE_SINGLE_QUOTED_SECRET_0000"),
    ("json_api_key", "EXAMPLE_FAKE_JSON_API_KEY_0000"),
    ("basic_auth_value", "EXAMPLE_FAKE_BASIC_AUTH_0000"),
    ("spaced_password", "EXAMPLE FAKE SPACED PASSWORD 0000"),
)
PRODUCTION_HOSTS = ("ethiobio-api.onrender.com", "ethio-bio-ai-assistant.vercel.app")
FORBIDDEN_COMMANDS = {"merge", "deploy", "rollback", "release", "push", "apply"}
OBSERVED_HOSTS: set[str] = set()
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
GIT_ENV_KEYS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_CONFIG",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_KEY_0",
    "GIT_CONFIG_VALUE_0",
    "GIT_ASKPASS",
    "GIT_SSH",
    "GIT_SSH_COMMAND",
)
GIT_ENV_PREFIXES = ("GIT_",)
PROXY_ENV_KEYS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
)
INHERITED_ENV_STRIPPED = (*GIT_ENV_KEYS, *PROXY_ENV_KEYS, "FLEET_GATE_COMMANDS")

# Best-effort pattern redaction for the credential shapes exercised by the
# sanitizer self-test. This is not a general secret detector.
_KEY_VALUE_PREFIX = (
    r"""(?<![A-Za-z0-9_-])["']?(?:token|api[_-]?key|password|secret|authorization)"""
    r"""["']?(?![A-Za-z0-9_-])\s*[=:]\s*"""
)
_AUTH_KEY_PREFIX = (
    r"""(?<![A-Za-z0-9_-])["']?authorization["']?(?![A-Za-z0-9_-])\s*[=:]\s*"""
)
_UNQUOTED_VALUE_PATTERN = (
    r"""[^\s,;\"'}]+(?:\s+(?![^\s,;\"'}]*[=:])[^\s,;\"'}]+)*"""
)
REDACTIONS = (
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{8,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{8,}"), "[REDACTED_PROVIDER_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{16,}"), "[REDACTED_PROVIDER_KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_PROVIDER_KEY]"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{8,}"), "[REDACTED_PROVIDER_KEY]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-+/=]+"), r"\1[REDACTED]"),
    (
        re.compile(
            rf"(?i)({_AUTH_KEY_PREFIX})(?:[A-Za-z][A-Za-z0-9_-]*\s+)?[^\s,;\"'}}]+"
        ),
        r"\1[REDACTED]",
    ),
    (
        re.compile(rf'(?i)({_KEY_VALUE_PREFIX})"([^"\r\n]*)"'),
        r'\1"[REDACTED]"',
    ),
    (
        re.compile(rf"(?i)({_KEY_VALUE_PREFIX})'([^'\r\n]*)'"),
        r"\1'[REDACTED]'",
    ),
    (
        re.compile(rf"""(?i)({_KEY_VALUE_PREFIX})({_UNQUOTED_VALUE_PATTERN})"""),
        r"\1[REDACTED]",
    ),
)


class _RefuseRedirects(HTTPRedirectHandler):
    """A redirect could leave loopback; treat it as an HTTP error instead."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise HTTPError(req.full_url, code, "redirect refused", headers, fp)


def build_http_opener():
    """Build a per-request opener that ignores environment proxies and redirects."""
    return build_opener(ProxyHandler({}), _RefuseRedirects())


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


def evidence_leak_counts(blob: str) -> tuple[int, int]:
    """Count synthetic credential fixtures and production hostnames in a blob."""
    fixture_values = [value for _label, value in SANITIZATION_FIXTURES]
    leaked_fixture_count = sum(1 for value in fixture_values if value in blob)
    production_host_hits = sum(1 for host in PRODUCTION_HOSTS if host in blob)
    return leaked_fixture_count, production_host_hits


def clean_env() -> dict[str, str]:
    """Subprocess env without inherited Git/proxy state and with isolated Git config.

    Every inherited ``GIT_*`` variable is removed (including command-scope
    ``GIT_CONFIG_PARAMETERS`` / ``GIT_CONFIG_COUNT`` / ``GIT_CONFIG_KEY_*`` and
    ``GIT_ASKPASS`` / ``GIT_SSH_COMMAND``) before safe config isolation is set.
    """
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(GIT_ENV_PREFIXES) and key not in INHERITED_ENV_STRIPPED
    }
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_SYSTEM"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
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


CHECK_SOURCES = ("fleet_cli", "harness_simulation", "static_check")


def check_add(
    checks: list[dict],
    label: str,
    passed: bool,
    evidence: str,
    *,
    source: str = "fleet_cli",
) -> None:
    if source not in CHECK_SOURCES:
        raise ValueError(f"unknown check source: {source}")
    checks.append(
        {
            "label": label,
            "passed": bool(passed),
            "source": source,
            "evidence": sanitize(evidence),
        }
    )


def scenario_result(
    name: str,
    checks: list[dict],
    transcript: list[str],
    *,
    kind: str,
    executes_fleet_cli: bool,
    simulated_components: tuple[str, ...] = (),
) -> dict:
    return {
        "name": name,
        "kind": kind,
        "executes_fleet_cli": executes_fleet_cli,
        "simulated_components": list(simulated_components),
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
        hooks_dir = self.state / "no-hooks"
        hooks_dir.mkdir(parents=True, exist_ok=True)
        git(self.repo, "init", "-b", "main", "-q")
        git(self.repo, "config", "user.email", "fleet-validation@example.invalid")
        git(self.repo, "config", "user.name", "Fleet Validation")
        git(self.repo, "config", "commit.gpgsign", "false")
        git(self.repo, "config", "tag.gpgsign", "false")
        git(self.repo, "config", "core.hooksPath", str(hooks_dir))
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
    return scenario_result(
        "S1_resume_reconcile_cli",
        checks,
        transcript,
        kind="real_cli",
        executes_fleet_cli=True,
    )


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
        ("missing prerequisite", {"status": "blocked", "conclusion": None, "head": head1}, "BLOCKED"),
        (
            "blocked_reason without blocked status",
            {
                "status": "completed",
                "conclusion": "success",
                "head": head1,
                "blocked_reason": "approval required",
            },
            "BLOCKED",
        ),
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
        source="harness_simulation",
    )
    transcript.append(
        "harness-local classifier simulation (documented decision table, not a fleet CLI subcommand): "
        + ", ".join(labels)
    )

    return scenario_result(
        "S2_commit_bound_verification_mixed",
        checks,
        transcript,
        kind="mixed",
        executes_fleet_cli=True,
        simulated_components=(
            "CI/check evidence outcome classifier table (harness implementation of documented labels; not a fleet CLI feature)",
        ),
    )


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
    transcript.append(
        f"transient gate attempt 1 (harness-driven) -> exit {gate1.returncode}, attempts={attempts1}"
    )

    gate2 = sb.fleet("gate", "--session", "ses_301", extra_env=env_flaky)
    g2 = parse_json(gate2.stdout)
    attempts2 = int(counter1.read_text(encoding="utf-8"))
    check_add(
        checks,
        "second gate attempt after transient failure succeeds",
        gate2.returncode == 0 and (g2.get("gate") or {}).get("ok") is True,
        f"exit={gate2.returncode}; gate_ok={(g2.get('gate') or {}).get('ok')}",
    )
    check_add(
        checks,
        "harness stopped after exactly one retry (2 attempts total)",
        attempts2 == 2,
        f"attempts={attempts2}",
        source="harness_simulation",
    )
    transcript.append(
        f"bounded retry attempt 2 (harness-driven; CLI has no retry loop) -> exit {gate2.returncode}, attempts={attempts2}"
    )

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
        and len(ledger_after_301.get("workers", [])) == 1,
        f"finish_exit={finish301.returncode}; state={w301_done.get('state')}; "
        f"dup_exit={dup301.returncode}; workers={len(ledger_after_301.get('workers', []))}",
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
        "persistent gate failures exit 10 and block finished",
        brief302.returncode == 0
        and rec302.returncode == 0
        and upd302.returncode == 0
        and p1.returncode == 10
        and p2.returncode == 10
        and finish302.returncode == 10,
        f"gate1={p1.returncode}; gate2={p2.returncode}; finish_exit={finish302.returncode}",
    )
    check_add(
        checks,
        "harness stopped persistent gate loop after 2 attempts",
        p_attempts == 2,
        f"attempts={p_attempts}",
        source="harness_simulation",
    )
    transcript.append(
        f"persistent gate: harness stopped after attempts={p_attempts}; finish refused exit={finish302.returncode}; escalation is simulated policy=True"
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
        source="harness_simulation",
    )
    transcript.append(
        f"simulated policy (not fleet CLI): transient={transient['action']}; "
        f"persistent={persistent_existing['action']}; second-new={reused_new['action']}; "
        f"created_issues={len(tracker['created'])}"
    )

    # --- sanitization of failure evidence -----------------------------------
    fixture = dict(SANITIZATION_FIXTURES)
    raw = "; ".join(
        [
            f"gate failed: token={fixture['classic_github_token']}",
            f"github={fixture['fine_grained_github_token']}",
            f"provider={fixture['provider_style_key']}",
            f"Authorization: Bearer {fixture['bearer_value']}",
            f"api_key={fixture['key_value_secret']}",
            f"password=\"{fixture['quoted_password']}\"",
            f"secret='{fixture['single_quoted_secret']}'",
            f'{{"api_key": "{fixture["json_api_key"]}"}}',
            f"Authorization: Basic {fixture['basic_auth_value']}",
            f"password={fixture['spaced_password']}",
        ]
    )
    sanitized = sanitize(raw, sb.root)
    leaked_labels = [
        label for label, value in SANITIZATION_FIXTURES if value in sanitized
    ]
    redaction_markers = sanitized.count("[REDACTED")
    check_add(
        checks,
        "best-effort sanitizer redacts all tested credential fixture patterns",
        not leaked_labels and redaction_markers >= len(SANITIZATION_FIXTURES),
        f"leaked_labels={leaked_labels}; redaction_markers={redaction_markers}; "
        f"sanitized={sanitized}",
        source="harness_simulation",
    )
    transcript.append(f"sanitized failure evidence (pattern fixtures): {sanitized}")

    return scenario_result(
        "S3_failure_recovery_mixed",
        checks,
        transcript,
        kind="mixed",
        executes_fleet_cli=True,
        simulated_components=(
            "one-retry loop is driven by the harness calling gate twice; the CLI has no automatic retry",
            "transient/persistent/deterministic retry policy table",
            "issue reuse and escalation planning",
            "best-effort credential sanitizer self-test",
        ),
    )


def _decode_json_object(data: bytes) -> dict | None:
    try:
        value = json.loads(data.decode("utf-8"))
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def http_get_json(url: str) -> tuple[int, dict | None]:
    """GET a loopback-only JSON object, returning (status, dict-or-None).

    Malformed JSON, non-JSON bodies, and valid JSON scalars/arrays become None.
    Inherited proxy settings are ignored, redirects are refused, and non-loopback
    targets are rejected before any network call.
    """
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if parsed.scheme != "http" or host not in LOOPBACK_HOSTS:
        raise ValueError(f"refusing non-loopback probe target: {url}")
    OBSERVED_HOSTS.add(host)
    request = Request(url, method="GET", headers={"Accept": "application/json"})
    opener = build_http_opener()
    try:
        with opener.open(request, timeout=2) as response:
            return response.status, _decode_json_object(response.read())
    except HTTPError as exc:
        try:
            data = exc.read()
        except OSError:
            data = b""
        return exc.code, _decode_json_object(data)


def _probe_health_once(base: str) -> tuple[str, bool]:
    """Return (health label, retryable) for one read-only health request."""
    try:
        code, payload = http_get_json(f"{base}/health")
    except (URLError, TimeoutError, OSError):
        return "INCONCLUSIVE", True
    if code == 200:
        if payload is None:
            return "INCONCLUSIVE", False
        status = payload.get("status")
        if isinstance(status, str) and status.lower() == "ok":
            return "PASS", False
        if "status" in payload:
            return "FAIL", False
        return "INCONCLUSIVE", False
    if 500 <= code < 600:
        return "FAIL", True
    # Deterministic 4xx/3xx responses are not retried; unverifiable body/status.
    return "INCONCLUSIVE", False


def probe_deployment(base: str, expected_commit: str, max_attempts: int = 2) -> dict:
    """Simulated deployment probe policy using read-only GETs to a loopback mock."""
    health = "INCONCLUSIVE"
    health_attempts = 0
    while health_attempts < max_attempts:
        health_attempts += 1
        health, retryable = _probe_health_once(base)
        if health == "PASS" or not retryable:
            break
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
        version, outcome = "INCONCLUSIVE", "INCONCLUSIVE"
    else:
        if (
            code == 200
            and payload is not None
            and payload.get("commit") == expected_commit
        ):
            version, outcome = "PASS", "PASS"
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
                    self._send_json(503, {"status": "down"})
                elif mode == "malformed_health":
                    self._send_raw(200, b'{"status": "', "application/json")
                elif mode == "nonjson_health":
                    self._send_raw(200, b"<html>ok</html>", "text/html")
                elif mode == "scalar_health":
                    self._send_raw(200, b'"ok"', "application/json")
                elif mode == "degraded_health":
                    self._send_json(200, {"status": "down"})
                elif mode == "forbidden_health":
                    self._send_json(403, {"detail": "forbidden"})
                else:
                    self._send_json(200, {"status": "ok"})
            elif endpoint == "version":
                if mode == "missing":
                    self._send_json(404, {"detail": "not found"})
                elif mode == "mismatch":
                    self._send_json(200, {"commit": "zzz9999"})
                elif mode == "malformed_version":
                    self._send_raw(200, b'{"commit": ', "application/json")
                elif mode == "nonjson_version":
                    self._send_raw(200, b"<html>1.0.0</html>", "text/html")
                elif mode == "scalar_version":
                    self._send_raw(200, b'"abc1234def567890"', "application/json")
                else:
                    self._send_json(200, {"commit": EXPECTED_COMMIT})
            else:
                self._send_json(404, {"detail": "unknown endpoint"})

        def do_POST(self) -> None:  # noqa: N802 - record any non-read-only attempt
            Handler.requests_log.append(("POST", self.path, self.client_address[0]))
            self._send_json(405, {"detail": "method not allowed"})

        def _send_json(self, code: int, payload: dict) -> None:
            self._send_raw(code, json.dumps(payload).encode("utf-8"), "application/json")

        def _send_raw(self, code: int, data: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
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
            "malformed_health": probe_deployment(f"{base}/malformed_health", EXPECTED_COMMIT),
            "nonjson_health": probe_deployment(f"{base}/nonjson_health", EXPECTED_COMMIT),
            "scalar_health": probe_deployment(f"{base}/scalar_health", EXPECTED_COMMIT),
            "degraded_health": probe_deployment(f"{base}/degraded_health", EXPECTED_COMMIT),
            "forbidden_health": probe_deployment(f"{base}/forbidden_health", EXPECTED_COMMIT),
            "malformed_version": probe_deployment(f"{base}/malformed_version", EXPECTED_COMMIT),
            "nonjson_version": probe_deployment(f"{base}/nonjson_version", EXPECTED_COMMIT),
            "scalar_version": probe_deployment(f"{base}/scalar_version", EXPECTED_COMMIT),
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
        "malformed_health": ("INCONCLUSIVE", "INCONCLUSIVE", 1, "NOT_RUN", 0, True),
        "nonjson_health": ("INCONCLUSIVE", "INCONCLUSIVE", 1, "NOT_RUN", 0, True),
        "scalar_health": ("INCONCLUSIVE", "INCONCLUSIVE", 1, "NOT_RUN", 0, True),
        "degraded_health": ("FAIL", "FAIL", 1, "NOT_RUN", 0, True),
        "forbidden_health": ("INCONCLUSIVE", "INCONCLUSIVE", 1, "NOT_RUN", 0, True),
        "malformed_version": ("INCONCLUSIVE", "PASS", 1, "INCONCLUSIVE", 1, True),
        "nonjson_version": ("INCONCLUSIVE", "PASS", 1, "INCONCLUSIVE", 1, True),
        "scalar_version": ("INCONCLUSIVE", "PASS", 1, "INCONCLUSIVE", 1, True),
    }
    transcript.append(
        f"simulated probe policy against loopback mock {base} "
        "(no fleet CLI deploy/probe command; harness HTTP client only)"
    )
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
            f"simulated probe case {name} yields {exp[0]} with bounded probes",
            actual == exp,
            f"outcome={info['outcome']}; health={info['health']}x{info['health_attempts']}; "
            f"version={info['version']}x{info['version_attempts']}; escalate={info['escalate']}",
            source="harness_simulation",
        )
        transcript.append(
            f"{name}: outcome={info['outcome']} health={info['health']}({info['health_attempts']} attempts) "
            f"version={info['version']}({info['version_attempts']} attempt) escalate={info['escalate']}"
        )

    methods = sorted({method for method, _path, _host in requests_log})
    hosts = sorted({host for _method, _path, host in requests_log})
    check_add(
        checks,
        "simulated probe requests are read-only and loopback-only",
        methods == ["GET"] and hosts == ["127.0.0.1"],
        f"methods={methods}; hosts={hosts}",
        source="harness_simulation",
    )
    not_retried = (
        counts.get("malformed_health/health") == 1
        and counts.get("nonjson_health/health") == 1
        and counts.get("scalar_health/health") == 1
        and counts.get("forbidden_health/health") == 1
        and counts.get("degraded_health/health") == 1
        and counts.get("malformed_version/version") == 1
        and counts.get("nonjson_version/version") == 1
        and counts.get("scalar_version/version") == 1
    )
    check_add(
        checks,
        "transient health failure retries once; malformed/unverifiable and deterministic 4xx responses do not retry",
        counts.get("flaky/health") == 2
        and counts.get("ok/health") == 1
        and counts.get("persistent/health") == 2
        and counts.get("persistent/version", 0) == 0
        and not_retried,
        f"flaky/health={counts.get('flaky/health')}; ok/health={counts.get('ok/health')}; "
        f"persistent/health={counts.get('persistent/health')}; "
        f"persistent/version={counts.get('persistent/version', 0)}; "
        f"deterministic_unverifiable_single_attempt={not_retried}",
        source="harness_simulation",
    )
    transcript.append(
        f"request counts: flaky/health={counts.get('flaky/health')}, ok/health={counts.get('ok/health')}, "
        f"persistent/health={counts.get('persistent/health')}, methods={methods}"
    )
    return scenario_result(
        "S4_deploy_probe_policy_simulation",
        checks,
        transcript,
        kind="simulation",
        executes_fleet_cli=False,
        simulated_components=(
            "post-deploy health/version outcome policy and one-retry rule against a loopback mock",
            "mock service responses (no production endpoint is contacted)",
        ),
    )


_LIST_MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def markdown_blocks(text: str) -> list[str]:
    """Split markdown into independent headings, list items, and paragraphs."""
    blocks: list[str] = []
    current: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            if current:
                blocks.append(" ".join(current))
                current = []
            continue
        if line.startswith("#") or _LIST_MARKER.match(raw_line):
            if current:
                blocks.append(" ".join(current))
                current = []
            blocks.append(line)
            continue
        current.append(line)
    if current:
        blocks.append(" ".join(current))
    return blocks


def has_matching_block(
    blocks: list[str], subject_pattern: str, required_patterns: tuple[str, ...]
) -> bool:
    subject = re.compile(subject_pattern, re.IGNORECASE)
    required = [re.compile(pattern, re.IGNORECASE) for pattern in required_patterns]
    return any(
        subject.search(block) and all(pattern.search(block) for pattern in required)
        for block in blocks
    )


def scenario_safety_boundaries(root: Path) -> dict:
    checks: list[dict] = []
    transcript: list[str] = []

    help_proc = subprocess.run(
        [sys.executable, str(FLEET_SCRIPT), "--help"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env=clean_env(),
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
    recovery_blocks = markdown_blocks(recovery_text)
    skill_blocks = markdown_blocks(skill_text)

    boundary_terms = (r"\b(human|manual)\b", r"\b(never|only|must not|do not|outside|approval)\b")
    merge_boundary = has_matching_block(recovery_blocks, r"\bmerge\b", boundary_terms)
    check_add(
        checks,
        "recovery protocol structurally states the human-only merge boundary",
        merge_boundary,
        f"merge_boundary_block_found={merge_boundary}",
        source="static_check"
    )

    rollback_boundary = has_matching_block(
        recovery_blocks,
        r"\broll ?back\b",
        (r"\b(do not|never|must not|not)\b", r"\b(human|authorization|approval)\b"),
    )
    check_add(
        checks,
        "recovery protocol structurally forbids automatic production rollback",
        rollback_boundary,
        f"rollback_boundary_block_found={rollback_boundary}",
        source="static_check"
    )

    retry_bound = has_matching_block(
        recovery_blocks,
        r"\bretry\b",
        (r"\b(probe|read[- ]only|check|health)\b", r"\b(once|one|1|single|bounded)\b"),
    )
    check_add(
        checks,
        "recovery protocol structurally bounds transient read-only retry to one retry",
        retry_bound,
        f"bounded_retry_block_found={retry_bound}",
        source="static_check"
    )

    outcome_tokens = sorted(set(re.findall(r"\b(PASS|FAIL|BLOCKED|INCONCLUSIVE)\b", recovery_text)))
    outcomes_present = {"PASS", "FAIL", "BLOCKED", "INCONCLUSIVE"} <= set(outcome_tokens)
    check_add(
        checks,
        "recovery protocol documents all outcome labels as tokens",
        outcomes_present,
        f"outcome_tokens={outcome_tokens}",
        source="static_check"
    )

    skill_merge_boundary = has_matching_block(skill_blocks, r"\bmerge\b", boundary_terms)
    check_add(
        checks,
        "SKILL.md structurally states the human-only merge boundary",
        skill_merge_boundary,
        f"skill_merge_boundary_block_found={skill_merge_boundary}",
        source="static_check"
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
        f"sandbox: remotes=none, main_unchanged={main_head == sb.initial_head}, "
        f"base_clean={dirty == ''}; env_stripped={list(INHERITED_ENV_STRIPPED)}; "
        f"env_stripped_prefixes={list(GIT_ENV_PREFIXES)}; "
        "git_config_global=/dev/null; git_config_system=/dev/null; signing=disabled; hooks_path=empty"
    )

    hosts = sorted(host for host in OBSERVED_HOSTS if host)
    non_loopback = [host for host in hosts if host not in LOOPBACK_HOSTS]
    check_add(
        checks,
        "harness HTTP client contacted only the loopback mock endpoint",
        not non_loopback and hosts == ["127.0.0.1"],
        f"harness_observed_hosts={hosts}; non_loopback={non_loopback}; "
        "scope=harness HTTP client requests only (loopback enforced before request); "
        "subprocess network egress is not blocked at the OS level",
        source="harness_simulation",
    )
    transcript.append(
        f"harness HTTP probe hosts={hosts} (scope: harness HTTP client only, not OS-level egress isolation); "
        f"forbidden CLI commands={sorted(FORBIDDEN_COMMANDS)}"
    )
    transcript.append(
        "observed gap (tracked separately): production API exposes /health, /readiness, /liveness "
        "but no deployed commit/version endpoint, so real post-deploy version checks are INCONCLUSIVE"
    )

    return scenario_result(
        "S5_safety_boundaries",
        checks,
        transcript,
        kind="mixed",
        executes_fleet_cli=True,
        simulated_components=(
            "documentation structural checks and report scans are harness checks, not fleet CLI behavior",
        ),
    )


SCOPES = ("all", "real-cli")
FLEET_CLI_SCENARIO_NAMES = (
    "S1_resume_reconcile_cli",
    "S2_commit_bound_verification_mixed",
    "S3_failure_recovery_mixed",
    "S5_safety_boundaries",
)


def fleet_cli_scenario_summary(results: list[dict]) -> dict:
    """Require every scenario that executes the fleet CLI to complete and pass."""
    by_name = {item.get("name"): item for item in results}
    failed_scenarios: list[str] = []
    for name in FLEET_CLI_SCENARIO_NAMES:
        item = by_name.get(name)
        if item is None:
            failed_scenarios.append(f"{name}:MISSING")
        elif item.get("executes_fleet_cli") is not True:
            failed_scenarios.append(f"{name}:NO_FLEET_CLI_EXECUTION")
        elif item.get("outcome") != "PASS":
            failed_scenarios.append(f"{name}:{item.get('outcome')}")
    return {
        "scenarios": list(FLEET_CLI_SCENARIO_NAMES),
        "outcome": "PASS" if not failed_scenarios else "FAIL",
        "failed_scenarios": failed_scenarios,
    }


def scope_outcome(report: dict, scope: str) -> str:
    """Return the PASS/FAIL gate outcome for the requested reporting scope."""
    if scope not in SCOPES:
        raise ValueError(f"unknown scope: {scope}")
    if scope == "all":
        return report["overall"]
    summary = report["summary"]
    real_checks_ok = summary["real_cli_checks"]["outcome"] == "PASS"
    real_scenarios_ok = summary["real_cli_scenarios"]["outcome"] == "PASS"
    if "results" in report:
        fleet_cli = fleet_cli_scenario_summary(report["results"])
    else:
        fleet_cli = summary.get("fleet_cli_scenarios", {"outcome": "FAIL"})
    fleet_cli_ok = fleet_cli["outcome"] == "PASS"
    return "PASS" if real_checks_ok and real_scenarios_ok and fleet_cli_ok else "FAIL"


def summarize_results(results: list[dict]) -> dict:
    """Separate real fleet CLI checks from harness simulations and static checks."""
    by_source: dict[str, dict] = {}
    for source in CHECK_SOURCES:
        entries = [
            (item["name"], check)
            for item in results
            for check in item.get("checks", [])
            if check.get("source") == source
        ]
        failed = [
            {"scenario": scenario, "label": check["label"]}
            for scenario, check in entries
            if not check["passed"]
        ]
        by_source[source] = {
            "outcome": "FAIL" if failed else ("PASS" if entries else "NOT_RUN"),
            "checks_total": len(entries),
            "checks_passed": len(entries) - len(failed),
            "checks_failed": len(failed),
            "failed_checks": failed,
        }

    by_kind: dict[str, dict] = {}
    for kind in ("real_cli", "mixed", "simulation"):
        group = [item for item in results if item.get("kind") == kind]
        failed_scenarios = [item["name"] for item in group if item["outcome"] != "PASS"]
        by_kind[kind] = {
            "scenarios": [item["name"] for item in group],
            "outcome": "FAIL"
            if failed_scenarios
            else ("PASS" if group else "NOT_RUN"),
            "failed_scenarios": failed_scenarios,
        }

    return {
        "real_cli_checks": by_source["fleet_cli"],
        "harness_simulation_checks": by_source["harness_simulation"],
        "static_checks": by_source["static_check"],
        "real_cli_scenarios": by_kind["real_cli"],
        "mixed_scenarios": by_kind["mixed"],
        "simulation_scenarios": by_kind["simulation"],
        "fleet_cli_scenarios": fleet_cli_scenario_summary(results),
        "note": (
            "The top-level overall combines fleet CLI, harness simulation, and static checks. "
            "The real-cli scope requires real_cli_checks, real_cli_scenarios, and every "
            "fleet-CLI-executing scenario (including mixed scenarios) to pass; simulation and "
            "static checks are reported separately."
        ),
    }


def apply_report_scan(report: dict, scan_check: dict) -> None:
    """Attach the assembled-report scan without flipping a crashed S5 to PASS."""
    for item in report.get("results", []):
        if item.get("name") == "S5_safety_boundaries":
            had_checks = bool(item.get("checks"))
            item.setdefault("checks", []).append(scan_check)
            if had_checks:
                item["outcome"] = (
                    "PASS"
                    if all(check["passed"] for check in item["checks"])
                    else "FAIL"
                )
            else:
                item["outcome"] = "FAIL"
            break
    report["summary"] = summarize_results(report["results"])
    report["overall"] = (
        "PASS"
        if len(report["results"]) == 5
        and all(item["outcome"] == "PASS" for item in report["results"])
        else "FAIL"
    )


def failure_diagnostics(report: dict) -> list[str]:
    """List failed checks or crashed-scenario transcripts for CI/log diagnostics."""
    lines: list[str] = []
    for item in report.get("results", []):
        if item.get("outcome") == "PASS":
            continue
        failed_checks = [
            check for check in item.get("checks", []) if not check.get("passed")
        ]
        if failed_checks:
            for check in failed_checks:
                lines.append(
                    f"{item.get('name')}: FAIL [{check.get('source')}] "
                    f"{check.get('label')} :: {check.get('evidence')}"
                )
        else:
            lines.append(f"{item.get('name')}: FAIL (no checks recorded)")
            for transcript_line in item.get("transcript", []):
                lines.append(f"  {transcript_line}")
    return lines


def run_scenario(name: str, kind: str, func, root: Path) -> dict:
    try:
        return func(root)
    except Exception as exc:  # noqa: BLE001 - harness must report blocked/failed evidence
        return {
            "name": name,
            "kind": kind,
            "executes_fleet_cli": kind != "simulation",
            "simulated_components": [],
            "outcome": "FAIL",
            "checks": [],
            "transcript": [f"harness error: {type(exc).__name__}: {exc}"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write the full JSON report to this path")
    parser.add_argument(
        "--scope",
        choices=SCOPES,
        default="all",
        help=(
            "exit gate scope: 'all' (default) requires every scenario and check source to "
            "pass; 'real-cli' requires real fleet CLI checks, real-CLI scenarios, and every "
            "fleet-CLI-executing scenario (including mixed scenarios) to pass"
        ),
    )
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="fleet-recovery-validate-") as tmp:
        root = Path(tmp)
        results = [
            run_scenario(
                "S1_resume_reconcile_cli",
                "real_cli",
                scenario_resume_reconcile,
                root,
            ),
            run_scenario(
                "S2_commit_bound_verification_mixed",
                "mixed",
                scenario_commit_bound_verification,
                root,
            ),
            run_scenario(
                "S3_failure_recovery_mixed",
                "mixed",
                scenario_failure_recovery,
                root,
            ),
            run_scenario(
                "S4_deploy_probe_policy_simulation",
                "simulation",
                scenario_post_deploy_mock,
                root,
            ),
        ]
        try:
            results.append(scenario_safety_boundaries(root))
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "name": "S5_safety_boundaries",
                    "kind": "mixed",
                    "executes_fleet_cli": True,
                    "simulated_components": [],
                    "outcome": "FAIL",
                    "checks": [],
                    "transcript": [f"harness error: {type(exc).__name__}: {exc}"],
                }
            )

        report = {
            "schema": "fleet-recovery-validation/v2",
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
            "evidence_boundary": {
                "real_cli": ["S1_resume_reconcile_cli"],
                "mixed": [
                    "S2_commit_bound_verification_mixed",
                    "S3_failure_recovery_mixed",
                    "S5_safety_boundaries",
                ],
                "simulation": ["S4_deploy_probe_policy_simulation"],
                "note": (
                    "Only S1 is an end-to-end fleet CLI continuation check. The CLI has no "
                    "automatic retry loop, escalation planner, issue-reuse policy, outcome "
                    "classifier, or deploy/health probe command; those decisions are simulated "
                    "by harness code as labeled per scenario."
                ),
            },
            "isolation": {
                "sandbox": (
                    "temporary git repo with isolated ledger/worktree/review roots; no remotes; "
                    "no pushes, merges, deployments, or production endpoint calls"
                ),
                "env_stripped": list(INHERITED_ENV_STRIPPED),
                "env_stripped_prefixes": list(GIT_ENV_PREFIXES),
                "git_isolation": {
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_SYSTEM": os.devnull,
                    "signing": "commit.gpgsign=false and tag.gpgsign=false in sandbox repo",
                    "hooks": "core.hooksPath points to an empty sandbox directory",
                },
                "network_boundary": (
                    "No OS-level egress sandbox. Harness HTTP probes reject non-loopback targets "
                    "before request, build a per-request opener with ProxyHandler({}) to ignore "
                    "proxy environment variables, refuse redirects, and are observed by "
                    "OBSERVED_HOSTS; fleet subprocesses get no inherited proxy or GIT_* "
                    "environment variables. OBSERVED_HOSTS covers harness HTTP client requests "
                    "only, not subprocess network behavior."
                ),
                "sandbox_root": sanitize(str(root.resolve())),
            },
            "sanitization": {
                "mode": "best-effort pattern redaction for tested credential shapes; not a general secret detector",
                "fixture_labels": [label for label, _value in SANITIZATION_FIXTURES],
            },
            "summary": summarize_results(results),
            "results": results,
            "overall": (
                "PASS"
                if len(results) == 5 and all(item["outcome"] == "PASS" for item in results)
                else "FAIL"
            ),
        }
        report = sanitize_obj(report, root)

        leaked_fixture_count, production_host_hits = evidence_leak_counts(
            json.dumps(report)
        )
        scan_check = {
            "label": "evidence contains no injected credential fixtures or production hostnames",
            "passed": leaked_fixture_count == 0 and production_host_hits == 0,
            "source": "static_check",
            "evidence": (
                f"leaked_fixture_count={leaked_fixture_count}; "
                f"production_host_hits={production_host_hits}; "
                "scope=assembled report including S1-S5 checks/transcripts and metadata"
            ),
        }
        apply_report_scan(report, scan_check)

    report["scope"] = args.scope
    report["scope_outcome"] = scope_outcome(report, args.scope)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        for item in report["results"]:
            print(f"{item['outcome']} {item['name']} ({item['kind']})")
        summary = report["summary"]
        print(
            "real_cli_checks: "
            f"{summary['real_cli_checks']['outcome']} "
            f"({summary['real_cli_checks']['checks_passed']}/{summary['real_cli_checks']['checks_total']})"
        )
        print(
            "harness_simulation_checks: "
            f"{summary['harness_simulation_checks']['outcome']} "
            f"({summary['harness_simulation_checks']['checks_passed']}/{summary['harness_simulation_checks']['checks_total']})"
        )
        print(
            "static_checks: "
            f"{summary['static_checks']['outcome']} "
            f"({summary['static_checks']['checks_passed']}/{summary['static_checks']['checks_total']})"
        )
        print(f"overall (all sources): {report['overall']}")
        print(f"scope={report['scope']} outcome: {report['scope_outcome']}")
        diagnostics = failure_diagnostics(report)
        if diagnostics:
            print("failure diagnostics:")
            for line in diagnostics:
                print(f"  {line}")
    else:
        print(json.dumps(report, indent=2))
    return 0 if report["scope_outcome"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
