"""Sentry startup cost regression: don't import every optional framework."""

import sentry_sdk

from src import main


def test_init_sentry_disables_auto_enabling_integrations(monkeypatch):
    captured = {}
    monkeypatch.setattr(main.settings, "sentry_dsn", "https://public@sentry.example.com/1")
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: captured.update(kwargs))

    main._init_sentry()

    assert captured["auto_enabling_integrations"] is False
