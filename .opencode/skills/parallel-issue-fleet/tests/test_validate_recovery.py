"""Tests for the recovery validation harness (issue #162)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parent.parent / "scripts" / "validate_recovery.py"


def test_recovery_validation_harness_passes(tmp_path):
    output = tmp_path / "report.json"
    proc = subprocess.run(
        [sys.executable, str(HARNESS), "--output", str(output)],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(output.read_text(encoding="utf-8"))

    assert report["schema"] == "fleet-recovery-validation/v1"
    assert report["overall"] == "PASS"
    assert [item["name"] for item in report["results"]] == [
        "S1_resume_reconcile",
        "S2_commit_bound_verification",
        "S3_failure_recovery",
        "S4_post_deploy_mock",
        "S5_safety_boundaries",
    ]
    assert all(item["outcome"] == "PASS" for item in report["results"])
    assert all(item["checks"] for item in report["results"])

    blob = json.dumps(report)
    assert "ghp_FAKE_SECRET" not in blob
    assert "super-secret-bearer-value" not in blob
    assert "sk-fake-api-key" not in blob
    assert "ethiobio-api.onrender.com" not in blob
    assert "ethio-bio-ai-assistant.vercel.app" not in blob
    assert "<sandbox>" in blob
