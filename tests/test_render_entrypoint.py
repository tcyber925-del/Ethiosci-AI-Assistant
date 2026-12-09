"""Regression tests for the Render deploy entrypoint.

The DNS preflight used to call ``getent`` without a timeout. On a cold
resolver that call can block for minutes, and because the retry loop only
ran after a *failure*, the container sat silent until the resolver gave up.
"""

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "render-entrypoint.sh"


def _stub_getent(tmp_path: Path, body: str) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    getent = bin_dir / "getent"
    getent.write_text("#!/bin/sh\n" + body + "\n")
    getent.chmod(0o755)
    return bin_dir


def _run_entrypoint(bin_dir: Path, *command: str) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "DATABASE_URL": "postgresql://u:p@db.example.com:5432/x",
        "DNS_PREFLIGHT_TIMEOUT": "1",
        "DNS_PREFLIGHT_ATTEMPTS": "2",
        "DNS_PREFLIGHT_SLEEP": "0",
    }
    return subprocess.run(  # noqa: S603 - fixed script, test-controlled command
        ["/bin/sh", str(SCRIPT), *command],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_dns_preflight_bounds_a_hung_resolver(tmp_path):
    bin_dir = _stub_getent(tmp_path, "sleep 60")

    result = _run_entrypoint(bin_dir, "echo", "should-not-run")

    assert result.returncode == 1
    assert "DNS_PREFLIGHT_RETRY host=db.example.com attempt=1" in result.stdout
    assert "DNS_PREFLIGHT_FAIL host=db.example.com after 2 attempts" in result.stdout
    assert "should-not-run" not in result.stdout


def test_dns_preflight_resolves_and_execs_command(tmp_path):
    bin_dir = _stub_getent(tmp_path, "echo '203.0.113.10  STREAM db.example.com'")

    result = _run_entrypoint(bin_dir, "echo", "started")

    assert result.returncode == 0
    assert "DNS_PREFLIGHT_OK host=db.example.com ips=203.0.113.10," in result.stdout
    assert "started" in result.stdout
