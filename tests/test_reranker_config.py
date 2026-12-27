import sys
import types

import pytest
from structlog.testing import capture_logs

from src.config import settings


@pytest.fixture(autouse=True)
def _clear_reranker_cache():
    from src.retrieval import reranker

    reranker.reset_cross_encoder_cache()
    yield
    reranker.reset_cross_encoder_cache()


class TestRerankerConfig:
    def test_reranker_disabled_returns_none_without_loading(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", False)
        called = []

        fake_st = types.ModuleType("sentence_transformers")
        fake_st.CrossEncoder = lambda name: called.append(name)
        monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)

        assert reranker._get_or_create_cross_encoder() is None
        assert called == []

    def test_reranker_enabled_loads_model(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)

        fake_st = types.ModuleType("sentence_transformers")
        fake = object()
        fake_st.CrossEncoder = lambda name: fake
        monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)

        assert reranker._get_or_create_cross_encoder() is fake

    def test_reranker_defaults_to_disabled(self):
        # The deployed image has no sentence-transformers/torch, so reranking is
        # opt-in instead of silently no-op'ing behind an enabled flag.
        assert settings.enable_reranker is False

    def test_model_load_failure_is_retried_and_model_scoped(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)
        now = [1000.0]
        monkeypatch.setattr(reranker.time, "monotonic", lambda: now[0])
        calls = []

        def make_model(name):
            calls.append(name)
            if name == "bad-model" and calls.count(name) == 1:
                raise RuntimeError("transient model download error")
            return types.SimpleNamespace(model=name)

        fake_st = types.ModuleType("sentence_transformers")
        fake_st.CrossEncoder = make_model
        monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)

        assert reranker._get_or_create_cross_encoder("bad-model") is None
        # A different model is unaffected by the failed load.
        good = reranker._get_or_create_cross_encoder("good-model")
        assert good.model == "good-model"
        # Within the cooldown window the failed model is not retried.
        assert reranker._get_or_create_cross_encoder("bad-model") is None
        assert calls.count("bad-model") == 1
        # After the cooldown the transient failure is retried and can recover.
        now[0] += reranker._LOAD_RETRY_COOLDOWN_SECONDS
        recovered = reranker._get_or_create_cross_encoder("bad-model")
        assert recovered.model == "bad-model"
        assert calls.count("bad-model") == 2

    def test_concurrent_model_loads_are_locked(self, monkeypatch):
        import threading

        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)
        calls = []
        started = threading.Event()
        proceed = threading.Event()
        second_entered = threading.Event()
        model = types.SimpleNamespace(model="shared")

        def make_model(name):
            calls.append(name)
            if len(calls) > 1:
                second_entered.set()
            started.set()
            proceed.wait(2)
            return model

        fake_st = types.ModuleType("sentence_transformers")
        fake_st.CrossEncoder = make_model
        monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)

        results = []

        def load():
            results.append(reranker._get_or_create_cross_encoder("shared-model"))

        first = threading.Thread(target=load)
        second = threading.Thread(target=load)
        first.start()
        assert started.wait(2)
        second.start()
        second_entered.wait(0.2)
        proceed.set()
        first.join(2)
        second.join(2)

        assert not second_entered.is_set()
        assert calls == ["shared-model"]
        assert results == [model, model]

    def test_distinct_models_get_distinct_cached_instances(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)

        def make_model(name):
            return types.SimpleNamespace(model=name)

        fake_st = types.ModuleType("sentence_transformers")
        fake_st.CrossEncoder = make_model
        monkeypatch.setitem(sys.modules, "sentence_transformers", fake_st)

        model_a = reranker._get_or_create_cross_encoder("model-a")
        model_b = reranker._get_or_create_cross_encoder("model-b")

        assert model_a.model == "model-a"
        assert model_b.model == "model-b"
        assert reranker._get_or_create_cross_encoder("model-a") is model_a
        assert reranker._get_or_create_cross_encoder("model-b") is model_b


class TestRerankerBackendResolution:
    def test_none_when_disabled_even_with_backend_available(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", False)
        monkeypatch.setattr(settings, "jina_api_key", "sk-test")
        monkeypatch.setattr(reranker, "cross_encoder_available", lambda: True)

        assert reranker.resolve_reranker_backend() == "none"

    def test_cross_encoder_when_dependency_available(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)
        monkeypatch.setattr(settings, "jina_api_key", None)
        monkeypatch.setattr(reranker, "cross_encoder_available", lambda: True)

        assert reranker.resolve_reranker_backend() == "cross_encoder"

    def test_gateway_jina_is_not_claimed_for_adapter(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)
        monkeypatch.setattr(settings, "jina_api_key", "sk-test")
        monkeypatch.setattr(reranker, "cross_encoder_available", lambda: False)

        # The sync adapter Reranker cannot use the async hosted reranker...
        assert reranker.resolve_reranker_backend() == "none"
        # ...but the gateway can, and that is reported separately.
        assert reranker.gateway_reranker_backend() == "jina"

    def test_none_when_no_backend_available(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)
        monkeypatch.setattr(settings, "jina_api_key", None)
        monkeypatch.setattr(reranker, "cross_encoder_available", lambda: False)

        assert reranker.resolve_reranker_backend() == "none"


class TestRerankerBackendLogging:
    def test_startup_warns_when_enabled_but_no_backend(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)
        monkeypatch.setattr(settings, "jina_api_key", None)
        monkeypatch.setattr(reranker, "cross_encoder_available", lambda: False)

        with capture_logs() as logs:
            backend = reranker.log_reranker_backend()

        assert backend == "none"
        event = next(e for e in logs if e["event"] == "reranker_backend")
        assert event["backend"] == "none"
        assert event["log_level"] == "warning"

    def test_startup_reports_active_backend(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)
        monkeypatch.setattr(settings, "jina_api_key", None)
        monkeypatch.setattr(reranker, "cross_encoder_available", lambda: True)

        with capture_logs() as logs:
            backend = reranker.log_reranker_backend()

        assert backend == "cross_encoder"
        event = next(e for e in logs if e["event"] == "reranker_backend")
        assert event["backend"] == "cross_encoder"
        assert event["log_level"] == "info"

    def test_missing_dependency_reports_fallback(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)
        monkeypatch.setattr(settings, "jina_api_key", "sk-test")
        monkeypatch.setattr(reranker, "cross_encoder_available", lambda: False)

        with capture_logs() as logs:
            assert reranker._get_or_create_cross_encoder() is None

        event = next(e for e in logs if e["event"] == "reranker_cross_encoder_unavailable")
        assert event["gateway_backend"] == "jina"

    def test_failed_load_is_not_retried(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)
        monkeypatch.setattr(settings, "jina_api_key", None)
        monkeypatch.setattr(reranker, "cross_encoder_available", lambda: False)

        reranker._get_or_create_cross_encoder()
        with capture_logs() as logs:
            assert reranker._get_or_create_cross_encoder() is None

        # Negative result is cached: no repeated warning/import attempt.
        assert not [e for e in logs if e["event"] == "reranker_cross_encoder_unavailable"]

    def test_rerank_without_model_reports_skip_not_applied(self, monkeypatch):
        from src.retrieval import reranker

        monkeypatch.setattr(settings, "enable_reranker", True)
        monkeypatch.setattr(settings, "jina_api_key", None)
        monkeypatch.setattr(reranker, "cross_encoder_available", lambda: False)

        passages = [{"content": "first"}, {"content": "second"}]
        with capture_logs() as logs:
            out = reranker.Reranker().rerank("query", passages, top_k=1)

        assert out == [{"content": "first"}]
        events = [e["event"] for e in logs]
        assert "reranker_applied" not in events
        assert "reranker_skipped" in events
