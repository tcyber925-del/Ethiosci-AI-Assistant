"""Tests for followup run-triggering and the deleted-worker status fix.

Both bugs were hit against live Cloud: a paused sandbox accepted a followup
(send-message 409s when paused, so the message never landed) and an idle
conversation stored the message with `run: false` and never started a turn.
`status` also crashed because a deleted worker's start task returns `[null]`.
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
    spec = importlib.util.spec_from_file_location("fleet_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def fleet(monkeypatch):
    module = load_fleet()
    monkeypatch.setattr(module.time, "sleep", lambda *_: None)
    return module


def test_followup_resumes_paused_sandbox_and_starts_idle_turn(fleet, monkeypatch, capsys):
    calls = []
    state = {"status": "idle"}

    def conversation_row(conv):
        return {
            "sandbox_id": "sb1",
            "execution_status": state["status"],
            "conversation_url": "https://agent.test/api/conversations/c1",
            "session_api_key": "session-key",
        }

    def sandbox_info(sandbox_id):
        return {"id": sandbox_id, "status": "PAUSED"}

    def resume_sandbox(sandbox_id, **_kwargs):
        calls.append(("resume", sandbox_id))
        return {"id": sandbox_id, "status": "RUNNING"}

    def send(method, path, payload=None, timeout=60):
        calls.append(("send", payload["run"]))
        return {"success": True}

    def absolute(method, url, payload=None, session_key=None, timeout=60):
        calls.append(("run", url, session_key))
        state["status"] = "running"
        return {"success": True}

    monkeypatch.setattr(fleet, "conversation_row", conversation_row)
    monkeypatch.setattr(fleet, "sandbox_info", sandbox_info)
    monkeypatch.setattr(fleet, "resume_sandbox", resume_sandbox)
    monkeypatch.setattr(fleet, "request", send)
    monkeypatch.setattr(fleet, "absolute_request", absolute)

    fleet.cmd_followup(
        SimpleNamespace(conv="c1", message="fix it", run=False, timeout=5)
    )

    out = json.loads(capsys.readouterr().out)
    assert ("resume", "sb1") in calls
    # Idle worker: the message must ask the server to run the turn.
    assert ("send", True) in calls
    # And the loop must actually be woken, with the conversation's session key.
    assert calls[-1] == (
        "run",
        "https://agent.test/api/conversations/c1/run",
        "session-key",
    )
    assert out["execution_status"] == "running"


def test_followup_queues_for_a_busy_worker_without_starting_another_turn(
    fleet, monkeypatch, capsys
):
    sent = []

    def conversation_row(conv):
        return {
            "sandbox_id": "sb1",
            "execution_status": "running",
            "conversation_url": "https://agent.test/api/conversations/c1",
            "session_api_key": "session-key",
        }

    def sandbox_info(sandbox_id):
        return {"id": sandbox_id, "status": "RUNNING"}

    def send(method, path, payload=None, timeout=60):
        sent.append(payload["run"])
        return {"success": True}

    monkeypatch.setattr(fleet, "conversation_row", conversation_row)
    monkeypatch.setattr(fleet, "sandbox_info", sandbox_info)
    monkeypatch.setattr(fleet, "request", send)
    monkeypatch.setattr(
        fleet,
        "absolute_request",
        lambda *a, **k: pytest.fail("a busy worker must not be force-started"),
    )

    fleet.cmd_followup(
        SimpleNamespace(conv="c1", message="also add a test", run=False, timeout=5)
    )

    assert sent == [False]
    assert json.loads(capsys.readouterr().out)["execution_status"] == "running"


def test_status_skips_deleted_workers(fleet, monkeypatch, capsys):
    ledger = {
        "workers": [
            {"conversation_id": "c1", "status": "READY", "deleted": True},
        ]
    }
    monkeypatch.setattr(fleet, "load_ledger", lambda: ledger)
    monkeypatch.setattr(fleet, "save_ledger", lambda _ledger: None)
    monkeypatch.setattr(
        fleet,
        "refresh_worker",
        lambda worker: pytest.fail("deleted workers have no start task to poll"),
    )

    fleet.cmd_status(SimpleNamespace(wait=False, timeout=0, interval=0))

    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_start_conversation_is_a_no_op_when_already_running(fleet, monkeypatch):
    monkeypatch.setattr(
        fleet,
        "conversation_row",
        lambda conv: {"execution_status": "running", "sandbox_id": "sb1"},
    )
    monkeypatch.setattr(fleet, "sandbox_info", lambda sid: {"id": sid, "status": "RUNNING"})
    monkeypatch.setattr(
        fleet,
        "absolute_request",
        lambda *a, **k: pytest.fail("must not restart a running conversation"),
    )

    assert fleet.start_conversation("c1") == "running"
