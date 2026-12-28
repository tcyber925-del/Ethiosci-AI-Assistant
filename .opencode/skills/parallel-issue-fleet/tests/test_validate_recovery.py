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

    summary = report["summary"]
    assert summary["real_cli_checks"]["outcome"] == "PASS"
    assert summary["real_cli_scenarios"]["outcome"] == "PASS"
    assert summary["real_cli_scenarios"]["scenarios"] == ["S1_resume_reconcile_cli"]
    assert summary["harness_simulation_checks"]["outcome"] == "PASS"
    assert summary["static_checks"]["outcome"] == "PASS"
    assert summary["simulation_scenarios"]["outcome"] == "PASS"
    assert "overall combines fleet CLI, harness simulation, and static checks" in summary["note"]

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

    isolation = report["isolation"]
    assert "GIT_OBJECT_DIRECTORY" in isolation["env_stripped"]
    assert "HTTP_PROXY" in isolation["env_stripped"]
    assert isolation["git_isolation"]["GIT_CONFIG_GLOBAL"] == os.devnull
    assert isolation["git_isolation"]["GIT_CONFIG_SYSTEM"] == os.devnull
    assert "No OS-level egress sandbox" in isolation["network_boundary"]
    assert "OBSERVED_HOSTS covers harness HTTP client requests only" in isolation["network_boundary"]

    assert "best-effort" in report["sanitization"]["mode"]

    blob = json.dumps(report)
    for _label, value in HARNESS_MODULE.SANITIZATION_FIXTURES:
        assert value not in blob
    assert "ethiobio-api.onrender.com" not in blob
    assert "ethio-bio-ai-assistant.vercel.app" not in blob
    assert "<sandbox>" in blob


def test_clean_env_strips_git_object_directory_and_proxy_vars(monkeypatch):
    for key in HARNESS_MODULE.INHERITED_ENV_STRIPPED:
        monkeypatch.setenv(key, "sentinel")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/tmp/hostile-gitconfig")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/tmp/hostile-system-gitconfig")
    cleaned = HARNESS_MODULE.clean_env()
    for key in HARNESS_MODULE.INHERITED_ENV_STRIPPED:
        assert key not in cleaned
    assert cleaned["GIT_CONFIG_GLOBAL"] == os.devnull
    assert cleaned["GIT_CONFIG_SYSTEM"] == os.devnull
    assert cleaned["GIT_TERMINAL_PROMPT"] == "0"


def test_sanitize_redacts_synthetic_credential_patterns(tmp_path):
    fixture = dict(HARNESS_MODULE.SANITIZATION_FIXTURES)
    raw = (
        f"gate failed: token={fixture['classic_github_token']} "
        f"github={fixture['fine_grained_github_token']} "
        f"provider={fixture['provider_style_key']} "
        f"Authorization: Bearer {fixture['bearer_value']} "
        f"api_key={fixture['key_value_secret']} "
        f"path={tmp_path / 'worktree'}"
    )
    sanitized = HARNESS_MODULE.sanitize(raw, tmp_path)
    for label, value in HARNESS_MODULE.SANITIZATION_FIXTURES:
        assert value not in sanitized, f"synthetic fixture leaked: {label}"
    assert "[REDACTED_GH_TOKEN]" in sanitized
    assert "[REDACTED_PROVIDER_KEY]" in sanitized
    assert "<sandbox>/worktree" in sanitized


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
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("all_proxy", "http://127.0.0.1:9")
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


def test_http_get_json_rejects_non_loopback_without_request():
    with pytest.raises(ValueError, match="non-loopback"):
        HARNESS_MODULE.http_get_json("http://example.invalid/health")
