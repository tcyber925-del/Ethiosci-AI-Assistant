"""Tests for the recovery validation harness (issue #162)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parent.parent / "scripts" / "validate_recovery.py"


def _load_harness():
    spec = importlib.util.spec_from_file_location("validate_recovery", HARNESS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


HARNESS_MODULE = _load_harness()


@contextmanager
def _run_mock_server(responder):
    """Serve loopback-only test responses and yield the base URL."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - stdlib method name
            code, content_type, body = responder(self.path)
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # noqa: A002 - stdlib signature
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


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

    assert report["schema"] == "fleet-recovery-validation/v2"
    assert report["overall"] == "PASS"
    expected_names = [
        "S1_resume_reconcile_cli",
        "S2_commit_bound_verification_mixed",
        "S3_failure_recovery_mixed",
        "S4_deploy_probe_policy_simulation",
        "S5_safety_boundaries",
    ]
    assert [item["name"] for item in report["results"]] == expected_names
    assert [item["kind"] for item in report["results"]] == [
        "real_cli",
        "mixed",
        "mixed",
        "simulation",
        "mixed",
    ]
    assert [item["executes_fleet_cli"] for item in report["results"]] == [
        True,
        True,
        True,
        False,
        True,
    ]
    assert all(item["outcome"] == "PASS" for item in report["results"])
    assert all(item["checks"] for item in report["results"])

    boundary = report["evidence_boundary"]
    assert boundary["real_cli"] == ["S1_resume_reconcile_cli"]
    assert boundary["simulation"] == ["S4_deploy_probe_policy_simulation"]
    assert "no automatic retry loop" in boundary["note"]

    assert report["scope"] == "all"
    assert report["scope_outcome"] == "PASS"

    summary = report["summary"]
    assert summary["real_cli_checks"]["outcome"] == "PASS"
    assert summary["real_cli_scenarios"]["outcome"] == "PASS"
    assert summary["real_cli_scenarios"]["scenarios"] == ["S1_resume_reconcile_cli"]
    assert summary["harness_simulation_checks"]["outcome"] == "PASS"
    assert summary["static_checks"]["outcome"] == "PASS"
    assert summary["simulation_scenarios"]["outcome"] == "PASS"
    assert summary["fleet_cli_scenarios"]["outcome"] == "PASS"
    assert summary["fleet_cli_scenarios"]["scenarios"] == [
        "S1_resume_reconcile_cli",
        "S2_commit_bound_verification_mixed",
        "S3_failure_recovery_mixed",
        "S5_safety_boundaries",
    ]
    assert "fleet-CLI-executing scenario" in summary["note"]

    by_name = {item["name"]: item for item in report["results"]}
    assert {c["source"] for c in by_name["S1_resume_reconcile_cli"]["checks"]} == {"fleet_cli"}
    assert {c["source"] for c in by_name["S4_deploy_probe_policy_simulation"]["checks"]} == {
        "harness_simulation"
    }
    s2_sources = {c["source"] for c in by_name["S2_commit_bound_verification_mixed"]["checks"]}
    assert s2_sources == {"fleet_cli", "harness_simulation"}
    s3_sources = {c["source"] for c in by_name["S3_failure_recovery_mixed"]["checks"]}
    assert s3_sources == {"fleet_cli", "harness_simulation"}
    s5_sources = {c["source"] for c in by_name["S5_safety_boundaries"]["checks"]}
    assert s5_sources == {"fleet_cli", "static_check", "harness_simulation"}
    s5_scan_checks = [
        c
        for c in by_name["S5_safety_boundaries"]["checks"]
        if c["label"].startswith("evidence contains no injected credential fixtures")
    ]
    assert len(s5_scan_checks) == 1
    assert "assembled report including S1-S5" in s5_scan_checks[0]["evidence"]

    isolation = report["isolation"]
    assert "GIT_OBJECT_DIRECTORY" in isolation["env_stripped"]
    assert "GIT_CONFIG_PARAMETERS" in isolation["env_stripped"]
    assert "HTTP_PROXY" in isolation["env_stripped"]
    assert isolation["env_stripped_prefixes"] == ["GIT_"]
    assert isolation["git_isolation"]["GIT_CONFIG_GLOBAL"] == os.devnull
    assert isolation["git_isolation"]["GIT_CONFIG_SYSTEM"] == os.devnull
    assert "No OS-level egress sandbox" in isolation["network_boundary"]
    assert "OBSERVED_HOSTS covers harness HTTP client requests only" in isolation["network_boundary"]

    assert "best-effort" in report["sanitization"]["mode"]
    assert {
        "quoted_password",
        "single_quoted_secret",
        "json_api_key",
        "basic_auth_value",
        "spaced_password",
    } <= set(report["sanitization"]["fixture_labels"])

    blob = json.dumps(report)
    for _label, value in HARNESS_MODULE.SANITIZATION_FIXTURES:
        assert value not in blob
    assert "ethiobio-api.onrender.com" not in blob
    assert "ethio-bio-ai-assistant.vercel.app" not in blob
    assert "<sandbox>" in blob


def test_clean_env_strips_git_object_directory_and_proxy_vars(monkeypatch):
    dynamic_git_keys = (
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
        "GIT_CONFIG_KEY_7",
        "GIT_CONFIG_VALUE_7",
        "GIT_ASKPASS",
        "GIT_SSH_COMMAND",
        "GIT_CUSTOM_HOSTILE",
    )
    stripped_keys = (*HARNESS_MODULE.INHERITED_ENV_STRIPPED, *dynamic_git_keys)
    for key in stripped_keys:
        monkeypatch.setenv(key, "sentinel")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/tmp/hostile-gitconfig")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/tmp/hostile-system-gitconfig")
    cleaned = HARNESS_MODULE.clean_env()
    for key in stripped_keys:
        assert key not in cleaned
    assert cleaned["GIT_CONFIG_GLOBAL"] == os.devnull
    assert cleaned["GIT_CONFIG_SYSTEM"] == os.devnull
    assert cleaned["GIT_TERMINAL_PROMPT"] == "0"


def test_sanitize_redacts_synthetic_credential_patterns(tmp_path):
    fixture = dict(HARNESS_MODULE.SANITIZATION_FIXTURES)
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
            f"path={tmp_path / 'worktree'}",
        ]
    )
    sanitized = HARNESS_MODULE.sanitize(raw, tmp_path)
    for label, value in HARNESS_MODULE.SANITIZATION_FIXTURES:
        assert value not in sanitized, f"synthetic fixture leaked: {label}"
    assert "[REDACTED_GH_TOKEN]" in sanitized
    assert "[REDACTED_PROVIDER_KEY]" in sanitized
    assert 'password="[REDACTED]"' in sanitized
    assert "secret='[REDACTED]'" in sanitized
    assert '"api_key": "[REDACTED]"' in sanitized
    assert "Authorization: [REDACTED]" in sanitized
    assert "password=[REDACTED]" in sanitized
    assert "<sandbox>/worktree" in sanitized


def test_sanitize_redacts_non_bearer_auth_and_spaced_values():
    assert (
        HARNESS_MODULE.sanitize("Authorization: Basic dXNlcjpwYXNz")
        == "Authorization: [REDACTED]"
    )
    assert (
        HARNESS_MODULE.sanitize("password=foo bar next=1 field") == "password=[REDACTED] next=1 field"
    )
    assert (
        HARNESS_MODULE.sanitize('{"authorization": "Basic dXNlcjpwYXNz"}')
        == '{"authorization": "[REDACTED]"}'
    )


def test_evidence_leak_counts_detects_fixtures_and_production_hosts():
    fixture_value = HARNESS_MODULE.SANITIZATION_FIXTURES[0][1]
    host = HARNESS_MODULE.PRODUCTION_HOSTS[0]
    leaked, prod_hits = HARNESS_MODULE.evidence_leak_counts(f"{fixture_value} {host}")
    assert leaked == 1
    assert prod_hits == 1
    assert HARNESS_MODULE.evidence_leak_counts("clean evidence") == (0, 0)


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b'{"status": ', "application/json"),
        (b"<html>ok</html>", "text/html"),
        (b'"ok"', "application/json"),
        (b"42", "application/json"),
    ],
)
def test_probe_unverifiable_health_is_inconclusive_without_crash(body, content_type):
    calls: list[str] = []

    def responder(path: str):
        calls.append(path)
        if path.endswith("/health"):
            return 200, content_type, body
        return 200, "application/json", b'{"commit": "abc1234def567890"}'

    with _run_mock_server(responder) as base:
        result = HARNESS_MODULE.probe_deployment(base, "abc1234def567890")

    assert result["outcome"] == "INCONCLUSIVE"
    assert result["health"] == "INCONCLUSIVE"
    assert result["health_attempts"] == 1
    assert result["version"] == "NOT_RUN"
    assert result["version_attempts"] == 0
    assert calls == ["/health"]


@pytest.mark.parametrize("status", [400, 403, 404])
def test_probe_does_not_retry_deterministic_4xx_health(status):
    calls: list[str] = []

    def responder(path: str):
        calls.append(path)
        return status, "application/json", b'{"detail": "no"}'

    with _run_mock_server(responder) as base:
        result = HARNESS_MODULE.probe_deployment(base, "abc1234def567890")

    assert result["outcome"] == "INCONCLUSIVE"
    assert result["health_attempts"] == 1
    assert calls == ["/health"]


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b'{"commit": ', "application/json"),
        (b"<html>1.0.0</html>", "text/html"),
        (b'"abc1234def567890"', "application/json"),
        (b"null", "application/json"),
    ],
)
def test_probe_unverifiable_version_is_inconclusive(body, content_type):
    calls: list[str] = []

    def responder(path: str):
        calls.append(path)
        if path.endswith("/health"):
            return 200, "application/json", b'{"status": "ok"}'
        return 200, content_type, body

    with _run_mock_server(responder) as base:
        result = HARNESS_MODULE.probe_deployment(base, "abc1234def567890")

    assert result["outcome"] == "INCONCLUSIVE"
    assert result["health"] == "PASS"
    assert result["version"] == "INCONCLUSIVE"
    assert result["version_attempts"] == 1
    assert calls == ["/health", "/version"]


def test_probe_ignores_inherited_proxy_settings(monkeypatch):
    proxy_calls: list[str] = []

    def proxy_responder(path: str):
        proxy_calls.append(path)
        return 502, "application/json", b'{"error": "proxy should not be used"}'

    build_calls: list[int] = []
    real_build_opener = HARNESS_MODULE.build_opener

    def tracking_build_opener(*args, **kwargs):
        build_calls.append(1)
        return real_build_opener(*args, **kwargs)

    monkeypatch.setattr(HARNESS_MODULE, "build_opener", tracking_build_opener)

    with _run_mock_server(proxy_responder) as proxy_base:
        for name in (
            "HTTP_PROXY",
            "http_proxy",
            "HTTPS_PROXY",
            "https_proxy",
            "ALL_PROXY",
            "all_proxy",
        ):
            monkeypatch.setenv(name, proxy_base)
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)

        def responder(path: str):
            if path.endswith("/health"):
                return 200, "application/json", b'{"status": "ok"}'
            return 200, "application/json", b'{"commit": "abc1234def567890"}'

        with _run_mock_server(responder) as base:
            result = HARNESS_MODULE.probe_deployment(base, "abc1234def567890")

    assert result["outcome"] == "PASS"
    assert result["health"] == "PASS"
    assert result["version"] == "PASS"
    assert proxy_calls == []
    assert len(build_calls) >= 2


def test_http_get_json_rejects_non_loopback_without_request():
    with pytest.raises(ValueError, match="non-loopback"):
        HARNESS_MODULE.http_get_json("http://example.invalid/health")


def test_scope_outcome_separates_real_cli_from_simulation_failures():
    report = {
        "overall": "FAIL",
        "summary": {
            "real_cli_checks": {"outcome": "PASS"},
            "real_cli_scenarios": {"outcome": "PASS"},
            "fleet_cli_scenarios": {"outcome": "PASS"},
        },
    }
    assert HARNESS_MODULE.scope_outcome(report, "all") == "FAIL"
    assert HARNESS_MODULE.scope_outcome(report, "real-cli") == "PASS"

    report["summary"]["real_cli_checks"]["outcome"] = "FAIL"
    assert HARNESS_MODULE.scope_outcome(report, "real-cli") == "FAIL"
    report["summary"]["real_cli_checks"]["outcome"] = "PASS"
    report["summary"]["real_cli_scenarios"]["outcome"] = "FAIL"
    assert HARNESS_MODULE.scope_outcome(report, "real-cli") == "FAIL"
    report["summary"]["real_cli_scenarios"]["outcome"] = "PASS"
    report["summary"]["fleet_cli_scenarios"]["outcome"] = "FAIL"
    assert HARNESS_MODULE.scope_outcome(report, "real-cli") == "FAIL"
    with pytest.raises(ValueError, match="unknown scope"):
        HARNESS_MODULE.scope_outcome(report, "invalid")


def test_scope_outcome_fails_when_mixed_real_cli_scenario_crashes():
    results = [
        {
            "name": "S1_resume_reconcile_cli",
            "kind": "real_cli",
            "executes_fleet_cli": True,
            "outcome": "PASS",
            "checks": [{"source": "fleet_cli", "passed": True}],
        },
        {
            "name": "S2_commit_bound_verification_mixed",
            "kind": "mixed",
            "executes_fleet_cli": True,
            "outcome": "FAIL",
            "checks": [],
        },
        {
            "name": "S3_failure_recovery_mixed",
            "kind": "mixed",
            "executes_fleet_cli": True,
            "outcome": "PASS",
            "checks": [],
        },
        {
            "name": "S4_deploy_probe_policy_simulation",
            "kind": "simulation",
            "executes_fleet_cli": False,
            "outcome": "FAIL",
            "checks": [],
        },
        {
            "name": "S5_safety_boundaries",
            "kind": "mixed",
            "executes_fleet_cli": True,
            "outcome": "PASS",
            "checks": [],
        },
    ]
    report = {
        "overall": "FAIL",
        "summary": {
            "real_cli_checks": {"outcome": "PASS"},
            "real_cli_scenarios": {"outcome": "PASS"},
        },
        "results": results,
    }
    assert HARNESS_MODULE.scope_outcome(report, "all") == "FAIL"
    assert HARNESS_MODULE.scope_outcome(report, "real-cli") == "FAIL"
    assert HARNESS_MODULE.fleet_cli_scenario_summary(results)["failed_scenarios"] == [
        "S2_commit_bound_verification_mixed:FAIL"
    ]

    results[1]["outcome"] = "PASS"
    results[3]["outcome"] = "FAIL"
    report["overall"] = "FAIL"
    assert HARNESS_MODULE.scope_outcome(report, "real-cli") == "PASS"


def test_crashed_s5_is_not_flipped_to_pass_by_report_scan():
    report = {
        "results": [
            {
                "name": "S1_resume_reconcile_cli",
                "kind": "real_cli",
                "executes_fleet_cli": True,
                "outcome": "PASS",
                "checks": [{"source": "fleet_cli", "label": "ok", "passed": True}],
                "transcript": [],
            },
            {
                "name": "S2_commit_bound_verification_mixed",
                "kind": "mixed",
                "executes_fleet_cli": True,
                "outcome": "PASS",
                "checks": [{"source": "fleet_cli", "label": "ok", "passed": True}],
                "transcript": [],
            },
            {
                "name": "S3_failure_recovery_mixed",
                "kind": "mixed",
                "executes_fleet_cli": True,
                "outcome": "PASS",
                "checks": [{"source": "fleet_cli", "label": "ok", "passed": True}],
                "transcript": [],
            },
            {
                "name": "S4_deploy_probe_policy_simulation",
                "kind": "simulation",
                "executes_fleet_cli": False,
                "outcome": "PASS",
                "checks": [
                    {"source": "harness_simulation", "label": "ok", "passed": True}
                ],
                "transcript": [],
            },
            {
                "name": "S5_safety_boundaries",
                "kind": "mixed",
                "executes_fleet_cli": True,
                "outcome": "FAIL",
                "checks": [],
                "transcript": ["harness error: RuntimeError: boom"],
            },
        ]
    }
    scan_check = {
        "label": "evidence contains no injected credential fixtures or production hostnames",
        "passed": True,
        "source": "static_check",
        "evidence": "leaked_fixture_count=0; production_host_hits=0",
    }
    HARNESS_MODULE.apply_report_scan(report, scan_check)
    s5 = next(item for item in report["results"] if item["name"] == "S5_safety_boundaries")
    assert s5["outcome"] == "FAIL"
    assert s5["checks"] == [scan_check]
    assert report["overall"] == "FAIL"
    assert report["summary"]["fleet_cli_scenarios"]["outcome"] == "FAIL"
    assert report["summary"]["fleet_cli_scenarios"]["failed_scenarios"] == [
        "S5_safety_boundaries:FAIL"
    ]
    assert HARNESS_MODULE.scope_outcome(report, "real-cli") == "FAIL"
    diagnostics = HARNESS_MODULE.failure_diagnostics(report)
    assert any("S5_safety_boundaries: FAIL (no checks recorded)" in line for line in diagnostics)
    assert any("harness error: RuntimeError: boom" in line for line in diagnostics)

    # A normal S5 with existing checks is still recomputed from all checks.
    report["results"][-1]["checks"] = [
        {"source": "fleet_cli", "label": "ok", "passed": True}
    ]
    report["results"][-1]["outcome"] = "PASS"
    HARNESS_MODULE.apply_report_scan(report, scan_check)
    assert report["results"][-1]["outcome"] == "PASS"
    assert report["overall"] == "PASS"


def test_failure_diagnostics_lists_failed_checks_and_crashed_scenarios():
    report = {
        "results": [
            {
                "name": "S1_resume_reconcile_cli",
                "outcome": "PASS",
                "checks": [{"passed": True}],
                "transcript": [],
            },
            {
                "name": "S2_commit_bound_verification_mixed",
                "outcome": "FAIL",
                "checks": [
                    {
                        "passed": False,
                        "source": "fleet_cli",
                        "label": "gate binds commit",
                        "evidence": "exit=0; expected exit 10",
                    }
                ],
                "transcript": [],
            },
            {
                "name": "S3_failure_recovery_mixed",
                "outcome": "FAIL",
                "checks": [],
                "transcript": ["harness error: RuntimeError: boom"],
            },
        ]
    }
    lines = HARNESS_MODULE.failure_diagnostics(report)
    assert any(
        "S2_commit_bound_verification_mixed: FAIL [fleet_cli] gate binds commit "
        ":: exit=0; expected exit 10" in line
        for line in lines
    )
    assert any(
        "S3_failure_recovery_mixed: FAIL (no checks recorded)" in line for line in lines
    )
    assert any("harness error: RuntimeError: boom" in line for line in lines)
    assert not any("S1_resume_reconcile_cli" in line for line in lines)
    assert HARNESS_MODULE.failure_diagnostics({"results": []}) == []


def test_recovery_validation_harness_real_cli_scope(tmp_path):
    output = tmp_path / "real-cli-report.json"
    proc = subprocess.run(
        [sys.executable, str(HARNESS), "--scope", "real-cli", "--output", str(output)],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["scope"] == "real-cli"
    assert report["scope_outcome"] == "PASS"
    assert report["summary"]["real_cli_checks"]["outcome"] == "PASS"
    assert report["summary"]["real_cli_scenarios"]["outcome"] == "PASS"
    assert report["summary"]["fleet_cli_scenarios"]["outcome"] == "PASS"
