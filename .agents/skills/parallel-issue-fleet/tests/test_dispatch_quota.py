"""Tests for the dispatch quota pre-check.

A dead API credential used to look like an unavailable quota endpoint, so
`dispatch --dry-run` printed a green plan and exited 0 while every call was 401.
These tests pin the distinction: a 401/403 is an auth failure and is refused
unless the caller explicitly opts out, and any other probe failure is refused by
default because the quota is unknown.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "fleet.py"


def load_fleet():
    spec = importlib.util.spec_from_file_location("fleet_quota_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def fleet(monkeypatch, tmp_path):
    module = load_fleet()
    monkeypatch.setenv("FLEET_LEDGER", str(tmp_path / "ledger.json"))
    return module


def dispatch_args(**overrides):
    values = dict(
        repo="owner/name",
        issue="1",
        slug="probe",
        base="main",
        branch=None,
        dry_run=True,
        max_workers=4,
        wait=0,
        interval=0,
        fallback=False,
        sandbox_id=None,
        allow_unknown_quota=False,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def quota_request(monkeypatch, fleet, behaviour):
    """Replace request() with a recorder; no network is touched."""
    calls = []

    def fake_request(method, path, payload=None, timeout=60):
        calls.append((method, path))
        if isinstance(behaviour, Exception):
            raise behaviour
        return behaviour

    monkeypatch.setattr(fleet, "request", fake_request)
    return calls


def test_auth_failure_refuses_real_dispatch(fleet, monkeypatch, capsys):
    calls = quota_request(
        monkeypatch,
        fleet,
        fleet.ApiError(401, "/api/quota/status", '{"error":"NoCredentialsError"}'),
    )

    with pytest.raises(SystemExit) as excinfo:
        fleet.cmd_dispatch(dispatch_args(dry_run=False))

    assert excinfo.value.code == 8
    err = json.loads(capsys.readouterr().err)
    assert err["ok"] is False
    assert "authentication" in err["error"]
    assert "OPENHANDS_API_KEY" in err["error"]
    # Refused before any launch request.
    assert calls == [("GET", "/api/quota/status")]


def test_auth_failure_fails_dry_run(fleet, monkeypatch, capsys):
    quota_request(monkeypatch, fleet, fleet.ApiError(403, "/api/quota/status", "forbidden"))

    with pytest.raises(SystemExit) as excinfo:
        fleet.cmd_dispatch(dispatch_args(dry_run=True))

    assert excinfo.value.code == 8
    err = json.loads(capsys.readouterr().err)
    assert "authentication" in err["error"]


def test_unavailable_quota_is_refused_by_default(fleet, monkeypatch, capsys):
    quota_request(monkeypatch, fleet, fleet.ApiError(503, "/api/quota/status", "down"))

    with pytest.raises(SystemExit) as excinfo:
        fleet.cmd_dispatch(dispatch_args(dry_run=True))

    assert excinfo.value.code == 8
    err = json.loads(capsys.readouterr().err)
    assert "could not be verified" in err["error"]
    assert "--allow-unknown-quota" in err["error"]


def test_malformed_quota_response_is_treated_as_unknown(fleet, monkeypatch, capsys):
    quota_request(monkeypatch, fleet, ValueError("not json"))

    with pytest.raises(SystemExit) as excinfo:
        fleet.cmd_dispatch(dispatch_args(dry_run=True))

    assert excinfo.value.code == 8
    err = json.loads(capsys.readouterr().err)
    assert "not JSON" in err["error"]


def test_unavailable_quota_allowed_with_flag_and_warns(fleet, monkeypatch, capsys):
    quota_request(monkeypatch, fleet, fleet.ApiError(503, "/api/quota/status", "down"))

    fleet.cmd_dispatch(dispatch_args(dry_run=True, allow_unknown_quota=True))

    captured = capsys.readouterr()
    assert "warning" in captured.err.lower()
    out = json.loads(captured.out)
    assert out["ok"] is True
    assert out["dry_run"] is True
    assert out["guard"]["quota"]["checked"] is False
    assert out["guard"]["quota"]["auth_failed"] is False


def test_flag_also_overrides_auth_failure(fleet, monkeypatch, capsys):
    """--allow-unknown-quota restores the old proceed-on-any-probe-failure path."""
    quota_request(monkeypatch, fleet, fleet.ApiError(401, "/api/quota/status", "bad key"))

    fleet.cmd_dispatch(dispatch_args(dry_run=True, allow_unknown_quota=True))

    captured = capsys.readouterr()
    assert "authentication" in captured.err.lower()
    out = json.loads(captured.out)
    assert out["ok"] is True
    assert out["guard"]["quota"]["auth_failed"] is True


def test_healthy_quota_dry_run_exits_zero(fleet, monkeypatch, capsys):
    quota_request(
        monkeypatch,
        fleet,
        {
            "remaining": 5,
            "daily_limit": 10,
            "used_today": 5,
            "reset_at": "2026-12-06T00:00:00Z",
        },
    )

    fleet.cmd_dispatch(dispatch_args(dry_run=True))

    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["dry_run"] is True
    assert out["guard"]["quota"]["checked"] is True
    assert out["guard"]["quota"]["auth_failed"] is False
