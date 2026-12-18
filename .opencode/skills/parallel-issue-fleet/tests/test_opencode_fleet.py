"""Tests for the OpenCode provider: worktrees, ledger, cap, isolation, readiness."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "opencode_fleet.py"


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def run_fleet(repo: Path, *args: str, ledger: Path | None = None, root: Path | None = None,
              env_extra: dict | None = None):
    env = os.environ.copy()
    env["FLEET_LEDGER"] = str(ledger or repo / ".fleet" / "ledger.json")
    env["FLEET_WORKTREE_ROOT"] = str(root or repo.parent / "fleet-worktrees")
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def brief(repo: Path, issue: str, slug: str, *extra: str, **kwargs):
    return run_fleet(repo, "brief", "--repo", "owner/name", "--issue", issue, "--slug", slug, *extra, **kwargs)


def record(repo: Path, issue: str, session: str, **kwargs):
    return run_fleet(repo, "record", "--repo", "owner/name", "--issue", issue, "--session", session, **kwargs)


def out_of(proc: subprocess.CompletedProcess) -> dict:
    assert proc.stdout, proc.stderr
    return json.loads(proc.stdout)


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "fleet@example.com")
    git(repo, "config", "user.name", "Fleet Test")
    (repo / "README.md").write_text("hello\n")
    git(repo, "add", "README.md")
    git(repo, "commit", "-m", "init")
    return repo


def test_brief_creates_worktree_and_prints_subagent_call(tmp_path):
    repo = make_repo(tmp_path)
    proc = brief(repo, "101", "parsing")

    assert proc.returncode == 0, proc.stderr
    out = out_of(proc)
    assert out["tool_call"]["tool"] == "subagent"
    assert out["tool_call"]["args"]["agent"] == "general"
    assert "issue #101" in out["tool_call"]["args"]["description"]
    worktree = Path(out["worker"]["worktree_path"])
    assert worktree.is_dir()
    head = git(worktree, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    assert head == "issue/101-parsing"
    # The brief must send the worker into its worktree before anything else.
    assert str(worktree) in out["tool_call"]["args"]["prompt"]
    assert out["worker"]["state"] == "pending_create"


def test_brief_dry_run_creates_nothing(tmp_path):
    repo = make_repo(tmp_path)
    proc = brief(repo, "101", "parsing", "--dry-run")

    assert proc.returncode == 0, proc.stderr
    out = out_of(proc)
    assert out["dry_run"] is True
    assert not Path(out["worker"]["worktree_path"]).exists()
    assert not (repo / ".fleet" / "ledger.json").exists()


def test_brief_refuses_duplicate_issue_and_branch(tmp_path):
    repo = make_repo(tmp_path)
    assert brief(repo, "101", "parsing").returncode == 0

    again = brief(repo, "101", "parsing")
    assert again.returncode == 9, again.stdout

    same_branch = brief(repo, "102", "parsing", "--branch", "issue/101-parsing")
    assert same_branch.returncode == 9, same_branch.stdout


def test_worker_cap_is_three(tmp_path):
    repo = make_repo(tmp_path)
    for n in range(1, 4):
        proc = brief(repo, str(n), f"task-{n}")
        assert proc.returncode == 0, proc.stderr

    fourth = brief(repo, "4", "task-4")
    assert fourth.returncode == 7, fourth.stdout
    assert "cap reached" in json.loads(fourth.stderr)["error"]


def test_record_binds_session_and_close_frees_slot(tmp_path):
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    worktree = Path(out_of(run_fleet(repo, "status"))["workers"][0]["worktree_path"])

    recorded = record(repo, "101", "ses_abc")
    assert recorded.returncode == 0, recorded.stderr

    status = out_of(run_fleet(repo, "status"))
    assert status["live"] == 1
    assert status["workers"][0]["session_id"] == "ses_abc"

    closed = run_fleet(repo, "close", "--session", "ses_abc", "--force", "--confirmed")
    assert closed.returncode == 0, closed.stderr
    assert not worktree.exists()
    assert out_of(run_fleet(repo, "status"))["live"] == 0


def test_close_requires_force_for_a_working_worker(tmp_path):
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    record(repo, "101", "ses_abc")

    refused = run_fleet(repo, "close", "--session", "ses_abc", "--confirmed")
    assert refused.returncode == 12
    assert out_of(run_fleet(repo, "status"))["live"] == 1


def test_close_keeps_slot_when_worktree_removal_fails(tmp_path):
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    record(repo, "101", "ses_abc")
    worktree = Path(out_of(run_fleet(repo, "status"))["workers"][0]["worktree_path"])
    git(repo, "worktree", "lock", str(worktree))

    failed = run_fleet(repo, "close", "--session", "ses_abc", "--force", "--confirmed")
    assert failed.returncode == 13
    assert worktree.exists()
    assert out_of(run_fleet(repo, "status"))["live"] == 1

    git(repo, "worktree", "unlock", str(worktree))
    retried = run_fleet(repo, "close", "--session", "ses_abc", "--force", "--confirmed")
    assert retried.returncode == 0, retried.stderr
    assert not worktree.exists()


def test_verify_isolation_detects_base_checkout_leak(tmp_path):
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    record(repo, "101", "ses_abc")
    worktree = Path(out_of(run_fleet(repo, "status"))["workers"][0]["worktree_path"])
    (worktree / "change.txt").write_text("worker change\n")

    clean = run_fleet(repo, "verify-isolation")
    assert clean.returncode == 0, clean.stderr
    assert out_of(clean)["isolated"] is True

    # A worker that ignored `cd` writes into the base checkout instead.
    (repo / "leak.txt").write_text("leaked\n")
    dirty = run_fleet(repo, "verify-isolation")
    assert dirty.returncode == 11
    report = out_of(dirty)
    assert report["isolated"] is False
    assert report["base_repo_leaks"]


def test_verify_isolation_ignores_inherited_git_dir(tmp_path):
    """GIT_DIR/GIT_WORK_TREE must not redirect checks of the base checkout."""
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    record(repo, "101", "ses_abc")
    worktree = Path(out_of(run_fleet(repo, "status"))["workers"][0]["worktree_path"])
    (worktree / "change.txt").write_text("worker change\n")
    (repo / "leak.txt").write_text("leaked\n")

    proc = run_fleet(
        repo, "verify-isolation",
        env_extra={"GIT_DIR": str(worktree / ".git"), "GIT_WORK_TREE": str(worktree)},
    )
    assert proc.returncode == 11
    assert out_of(proc)["base_repo_leaks"]


def test_verify_isolation_flags_branch_drift(tmp_path):
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    record(repo, "101", "ses_abc")
    worktree = Path(out_of(run_fleet(repo, "status"))["workers"][0]["worktree_path"])
    git(worktree, "checkout", "-b", "wrong-branch")
    (worktree / "change.txt").write_text("worker change\n")

    proc = run_fleet(repo, "verify-isolation")
    assert proc.returncode == 11
    assert any("expected issue/101-parsing" in p for p in out_of(proc)["problems"])


def test_gate_must_pass_before_finished(tmp_path):
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    record(repo, "101", "ses_abc")
    pr = "https://github.com/owner/name/pull/1"

    blocked = run_fleet(repo, "update", "--session", "ses_abc", "--status", "finished", "--pr", pr)
    assert blocked.returncode == 10

    failed = run_fleet(
        repo, "gate", "--session", "ses_abc",
        env_extra={"FLEET_GATE_COMMANDS": json.dumps([["false"]])},
    )
    assert failed.returncode == 10
    assert out_of(failed)["gate"]["ok"] is False

    passed = run_fleet(
        repo, "gate", "--session", "ses_abc",
        env_extra={"FLEET_GATE_COMMANDS": json.dumps([["true"]])},
    )
    assert passed.returncode == 0, passed.stderr

    updated = run_fleet(repo, "update", "--session", "ses_abc", "--status", "finished", "--pr", pr)
    assert updated.returncode == 0, updated.stderr
    assert out_of(updated)["worker"]["state"] == "review_ready"

    review_worktree = Path(out_of(passed)["gate"]["review_worktree"])
    assert review_worktree.exists()
    closed = run_fleet(repo, "close", "--session", "ses_abc", "--confirmed")
    assert closed.returncode == 0, closed.stderr
    assert not review_worktree.exists()


def test_gate_is_invalidated_by_new_commits_and_followups(tmp_path):
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    record(repo, "101", "ses_abc")
    pr = "https://github.com/owner/name/pull/1"
    passed = run_fleet(
        repo, "gate", "--session", "ses_abc",
        env_extra={"FLEET_GATE_COMMANDS": json.dumps([["true"]])},
    )
    assert passed.returncode == 0, passed.stderr

    worktree = Path(out_of(run_fleet(repo, "status"))["workers"][0]["worktree_path"])
    (worktree / "new.txt").write_text("more work\n")
    git(worktree, "add", "new.txt")
    git(worktree, "commit", "-m", "more work")

    stale = run_fleet(repo, "update", "--session", "ses_abc", "--status", "finished", "--pr", pr)
    assert stale.returncode == 10
    assert "re-run" in json.loads(stale.stderr)["error"]

    followup = run_fleet(repo, "followup", "--session", "ses_abc", "--message", "fix it")
    assert followup.returncode == 0, followup.stderr
    assert out_of(followup)["worker"]["gate"] is None

    no_gate = run_fleet(repo, "update", "--session", "ses_abc", "--status", "finished", "--pr", pr)
    assert no_gate.returncode == 10


def test_qa_uses_saved_linear_body(tmp_path):
    repo = make_repo(tmp_path)
    body = tmp_path / "eng-42.md"
    body.write_text("## Acceptance criteria\n- A real check.\n")
    brief(repo, "ENG-42", "linear-x", "--source", "linear", "--body", str(body))
    record(repo, "ENG-42", "ses_lin")

    proc = run_fleet(repo, "qa", "--session", "ses_lin")
    assert proc.returncode == 0, proc.stderr
    out = out_of(proc)
    assert out["qa"]["source"] == "written"
    assert "A real check." in out["tool_call"]["args"]["prompt"]


def test_gate_is_invalidated_by_new_commits(tmp_path):
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    record(repo, "101", "ses_abc")
    pr = "https://github.com/owner/name/pull/1"

    passed = run_fleet(
        repo, "gate", "--session", "ses_abc",
        env_extra={"FLEET_GATE_COMMANDS": json.dumps([["true"]])},
    )
    assert passed.returncode == 0, passed.stderr
    review = Path(out_of(passed)["gate"]["review_worktree"])

    worktree = Path(out_of(run_fleet(repo, "status"))["workers"][0]["worktree_path"])
    (worktree / "later.txt").write_text("later\n")
    git(worktree, "add", "later.txt")
    git(worktree, "commit", "-m", "later")

    stale = run_fleet(repo, "update", "--session", "ses_abc", "--status", "finished", "--pr", pr)
    assert stale.returncode == 10

    run_fleet(repo, "followup", "--session", "ses_abc", "--message", "more")
    assert out_of(run_fleet(repo, "status"))["workers"][0]["gate"] is None

    closed = run_fleet(repo, "close", "--session", "ses_abc", "--force", "--confirmed")
    assert closed.returncode == 0, closed.stderr
    assert not review.exists()


def test_qa_prints_independent_review_call(tmp_path):
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    record(repo, "101", "ses_abc")
    run_fleet(
        repo, "update", "--session", "ses_abc", "--status", "working",
        "--pr", "https://github.com/owner/name/pull/7",
    )
    body = tmp_path / "issue.md"
    body.write_text("## Acceptance criteria\n- First.\n")

    proc = run_fleet(repo, "qa", "--session", "ses_abc", "--body", str(body))
    assert proc.returncode == 0, proc.stderr
    out = out_of(proc)
    assert out["tool_call"]["tool"] == "subagent"
    prompt = out["tool_call"]["args"]["prompt"]
    assert "independent QA" in prompt
    assert "- [ ] First." in prompt
    assert "gh pr diff 7" in prompt
    assert "<n>" not in prompt
    assert out["qa"]["source"] == "written"


def test_qa_uses_saved_linear_body(tmp_path):
    repo = make_repo(tmp_path)
    body = tmp_path / "eng-42.md"
    body.write_text("## Acceptance criteria\n- Linear check.\n")
    brief(repo, "ENG-42", "linear-x", "--source", "linear", "--body", str(body))
    record(repo, "ENG-42", "ses_lin")

    proc = run_fleet(repo, "qa", "--session", "ses_lin")
    assert proc.returncode == 0, proc.stderr
    prompt = out_of(proc)["tool_call"]["args"]["prompt"]
    assert "- [ ] Linear check." in prompt
    assert "git -C" in prompt


def test_qa_refuses_ready_for_human(tmp_path):
    repo = make_repo(tmp_path)
    brief(repo, "101", "parsing")
    record(repo, "101", "ses_abc")
    body = tmp_path / "issue.md"
    body.write_text("## Acceptance criteria\n- First.\n")

    proc = run_fleet(
        repo, "qa", "--session", "ses_abc", "--body", str(body), "--labels", "ready-for-human"
    )
    assert proc.returncode == 1


def test_readiness_label_and_stdin(tmp_path):
    repo = make_repo(tmp_path)
    env = os.environ.copy()
    env["FLEET_LEDGER"] = str(repo / ".fleet" / "ledger.json")

    plain = subprocess.run(
        [sys.executable, str(SCRIPT), "readiness"],
        input="A vague issue.\n", capture_output=True, text=True, env=env, timeout=60,
    )
    assert plain.returncode == 1

    labelled = subprocess.run(
        [sys.executable, str(SCRIPT), "readiness", "--labels", "ready-for-agent"],
        input="A vague issue.\n", capture_output=True, text=True, env=env, timeout=60,
    )
    assert labelled.returncode == 0, labelled.stderr
    assert json.loads(labelled.stdout)["source"] == "label"
