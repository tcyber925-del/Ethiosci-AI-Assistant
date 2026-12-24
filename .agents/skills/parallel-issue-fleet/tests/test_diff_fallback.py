"""End-to-end tests for `fleet.py diff` against a local HTTP server.

No mocks: the script's own urllib code path talks to a real socket, so a
regression in request handling or JSON shaping shows up here.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "fleet.py"

CHANGES = [
    {"status": "UPDATED", "path": "src/app/store.py"},
    {"status": "ADDED", "path": "tests/test_store.py"},
]

HTML_502 = (
    b"<!DOCTYPE html><html><head><title>Service Temporarily Unavailable</title>"
    b"</head><body>down</body></html>"
)


class Handler(BaseHTTPRequestHandler):
    """Serve git/changes always; git/diff behaviour is set per test."""

    diff_status = 502

    def log_message(self, *args):  # keep pytest output clean
        pass

    def do_GET(self):  # noqa: N802 - http.server API
        if "/git/changes" in self.path:
            body = json.dumps(CHANGES).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if "/git/diff" in self.path:
            status = type(self).diff_status
            if status == 200:
                body = json.dumps("--- a\n+++ b\n").encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(status)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(HTML_502)))
            self.end_headers()
            self.wfile.write(HTML_502)
            return
        self.send_response(404)
        self.end_headers()


@pytest.fixture
def server():
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def run_diff(server, *extra):
    host, port = server.server_address
    env = {
        **os.environ,
        "OPENHANDS_API_KEY": "test-key",
        "OH_CLOUD_BASE": f"http://{host}:{port}",
    }
    return subprocess.run(
        [sys.executable, str(SCRIPT), "diff", "--conv", "conv123", *extra],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )


def test_diff_falls_back_to_changes_on_502(server):
    Handler.diff_status = 502
    proc = run_diff(server, "--path", "src/app/store.py")

    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["ok"] is True
    assert out["degraded"] is True
    assert "502" in out["degraded_reason"]
    # Narrowed to the requested file, not the whole changeset.
    assert out["changes"] == [{"status": "UPDATED", "path": "src/app/store.py"}]
    # The full listing stays available so the reviewer can see the rest.
    assert len(out["all_changes"]) == 2


def test_diff_happy_path_is_not_degraded(server):
    Handler.diff_status = 200
    proc = run_diff(server, "--path", "src/app/store.py")

    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["ok"] is True
    assert "degraded" not in out
    assert out["changes"] == "--- a\n+++ b\n"


def test_diff_without_path_uses_changes(server):
    Handler.diff_status = 502  # must be irrelevant
    proc = run_diff(server)

    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["ok"] is True
    assert out["changes"] == CHANGES
    assert "degraded" not in out


def test_diff_client_error_still_fails(server):
    """A 404 must not be papered over by the fallback."""
    Handler.diff_status = 404
    proc = run_diff(server, "--path", "src/app/store.py")

    assert proc.returncode == 5
    err = json.loads(proc.stderr)
    assert err["ok"] is False
    assert "404" in err["error"]
