import json
from types import SimpleNamespace

import httpx
import pytest

from src.config import settings
from src.llm.manager import ProviderManager
from src.llm.providers.addis_ai import (
    AddisAIProvider,
    _build_request_payload,
    _parse_stream_line,
)

ADDIS_BASE = "https://api.addisassistant.com"
CHAT_URL = f"{ADDIS_BASE}/api/v1/chat_generate"


class _FakeClient:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls = []

    async def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        return self.responses.pop(0)

    def stream(self, method, url, **kwargs):
        self.calls.append(("stream", url, kwargs))
        response = self.responses.pop(0)

        class _Ctx:
            async def __aenter__(self):
                return response

            async def __aexit__(self, *args):
                return False

        return _Ctx()

    async def aclose(self):
        return None


class _FakeStreamResponse:
    def __init__(self, lines, status_code=200):
        self._lines = lines
        self.status_code = status_code

    async def aiter_lines(self):
        for line in self._lines:
            yield line


def _chat_response(
    text="ሰላም",
    model_version="Addis-፩-አሌፍ",
    status=200,
):
    return httpx.Response(
        status,
        json={
            "response_text": text,
            "finish_reason": "STOP",
            "usage_metadata": {
                "prompt_token_count": 10,
                "candidates_token_count": 5,
                "total_token_count": 15,
            },
            "modelVersion": model_version,
        },
    )


def _make_provider(monkeypatch, responses):
    monkeypatch.setattr(settings, "addis_ai_api_key", "sk-test")
    monkeypatch.setattr(settings, "addis_api_key", "")
    provider = AddisAIProvider()
    fake = _FakeClient(responses)
    provider._client = fake
    return provider, fake


class TestPayload:
    def test_builds_documented_payload(self):
        payload = _build_request_payload(
            [
                {"role": "system", "content": "Be concise"},
                {"role": "user", "content": "First"},
                {"role": "assistant", "content": "Answer"},
                {"role": "user", "content": "Second"},
            ],
            temperature=0.2,
            max_tokens=128,
            target_language="am",
        )
        assert payload["prompt"] == "Second"
        assert payload["target_language"] == "am"
        assert payload["system"] == "Be concise"
        assert payload["generation_config"] == {
            "temperature": 0.2,
            "maxOutputTokens": 128,
        }
        assert payload["conversation_history"] == [
            {"role": "user", "parts": [{"text": "First"}]},
            {"role": "assistant", "parts": [{"text": "Answer"}]},
        ]

    def test_single_user_message_has_no_history(self):
        payload = _build_request_payload(
            [{"role": "user", "content": "Hi"}],
            temperature=0.7,
            max_tokens=64,
            target_language="om",
        )
        assert payload["prompt"] == "Hi"
        assert "conversation_history" not in payload


class TestChat:
    async def test_chat_posts_and_returns_response(self, monkeypatch):
        provider, fake = _make_provider(monkeypatch, [_chat_response("ሰላም ዓለም")])

        result = await provider.chat([{"role": "user", "content": "Hi"}], max_tokens=64)

        assert result.content == "ሰላም ዓለም"
        assert result.provider == "addis"
        assert result.model.startswith("addis/")
        assert result.usage["total_tokens"] == 15
        assert result.usage["prompt_tokens"] == 10
        assert result.usage["completion_tokens"] == 5
        method, url, kwargs = fake.calls[0]
        assert method == "post"
        assert url == CHAT_URL
        assert kwargs["headers"]["x-api-key"] == "sk-test"
        assert kwargs["json"]["prompt"] == "Hi"
        assert kwargs["json"]["target_language"] == "am"

    async def test_chat_error_raises(self, monkeypatch):
        provider, _ = _make_provider(monkeypatch, [httpx.Response(401, text="invalid key")])
        with pytest.raises(RuntimeError, match="401"):
            await provider.chat([{"role": "user", "content": "Hi"}])

    async def test_chat_requires_key(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        monkeypatch.setattr(settings, "addis_api_key", "")
        provider = AddisAIProvider()
        with pytest.raises(RuntimeError, match="not configured"):
            await provider.chat([{"role": "user", "content": "Hi"}])
        await provider.close()


class TestStreaming:
    async def test_chat_stream_parses_sse_and_ndjson(self, monkeypatch):
        lines = [
            'data: {"response_text": "ሰላም "}',
            "",
            'data: {"response_text": "ዓለም"}',
            "data: [DONE]",
        ]
        provider, fake = _make_provider(monkeypatch, [_FakeStreamResponse(lines)])
        chunks = []
        async for chunk in provider.chat_stream([{"role": "user", "content": "Hi"}], max_tokens=32):
            chunks.append(chunk)

        assert chunks == ["ሰላም ", "ዓለም"]
        method, url, kwargs = fake.calls[0]
        assert method == "stream"
        assert url == CHAT_URL
        assert kwargs["json"]["stream"] is True

    async def test_chat_stream_raises_on_error_event(self, monkeypatch):
        lines = [json.dumps({"error": {"message": "bad key"}})]
        provider, _ = _make_provider(monkeypatch, [_FakeStreamResponse(lines)])

        async def _consume():
            async for _ in provider.chat_stream([{"role": "user", "content": "Hi"}]):
                pass

        with pytest.raises(RuntimeError, match="Addis AI stream error"):
            await _consume()

    def test_parse_stream_line_variants(self):
        assert _parse_stream_line('data: {"text": "abc"}') == "abc"
        assert (
            _parse_stream_line(
                json.dumps({"candidates": [{"content": {"parts": [{"text": "xyz"}]}}]})
            )
            == "xyz"
        )
        assert _parse_stream_line("data: [DONE]") == ""
        assert _parse_stream_line("event: message") == ""
        assert _parse_stream_line("not-json") == ""


class TestModelsAndHealth:
    async def test_available_models_lists_addis_model(self, monkeypatch):
        provider, _ = _make_provider(monkeypatch, [])
        assert await provider.is_available() is True
        models = await provider.get_available_models()
        assert models == ["Addis-፩-አሌፍ"]
        info = provider.get_info()
        assert info.name == "addis"
        assert info.available_models == ["Addis-፩-አሌፍ"]

    async def test_check_health_true_on_success_and_false_without_key(self, monkeypatch):
        provider, fake = _make_provider(monkeypatch, [_chat_response("pong")])
        assert await provider.check_health() is True
        assert fake.calls[0][0] == "post"

        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        monkeypatch.setattr(settings, "addis_api_key", "")
        no_key = AddisAIProvider()
        assert await no_key.check_health() is False
        await no_key.close()

    async def test_check_health_false_on_error(self, monkeypatch):
        provider, _ = _make_provider(monkeypatch, [httpx.Response(503, text="down")])
        assert await provider.check_health() is False


class TestProviderManagerIntegration:
    def _clear_keys(self, monkeypatch):
        monkeypatch.setattr(settings, "addis_ai_api_key", "")
        monkeypatch.setattr(settings, "addis_api_key", "")
        monkeypatch.setattr(settings, "openrouter_api_key", None)

    def test_addis_sits_between_ollama_and_openrouter(self, monkeypatch):
        self._clear_keys(monkeypatch)
        monkeypatch.setattr(settings, "addis_ai_api_key", "sk-test")
        monkeypatch.setattr(settings, "openrouter_api_key", "or-key")
        manager = ProviderManager()
        assert manager._fallback_chain[:3] == ["ollama", "addis", "openrouter"]
        assert "addis" in manager._providers

    def test_addis_omitted_without_key(self, monkeypatch):
        self._clear_keys(monkeypatch)
        monkeypatch.setattr(settings, "openrouter_api_key", "or-key")
        manager = ProviderManager()
        assert "addis" not in manager._providers
        assert manager._fallback_chain[:2] == ["ollama", "openrouter"]

    async def test_models_exposes_addis_when_configured(self, monkeypatch):
        self._clear_keys(monkeypatch)
        monkeypatch.setattr(settings, "addis_ai_api_key", "sk-test")
        manager = ProviderManager()

        class _FakeProvider:
            def __init__(self, name, models):
                self._name = name
                self._models = models

            async def is_available(self):
                return True

            async def get_available_models(self):
                return list(self._models)

        manager._providers = {
            "ollama": _FakeProvider("ollama", ["tinyllm"]),
            "addis": _FakeProvider("addis", ["Addis-፩-አሌፍ"]),
        }
        models = await manager.list_available_models()
        ids = {m["id"] for m in models}
        assert "addis/Addis-፩-አሌፍ" in ids

    async def test_route_uses_addis_breaker_and_falls_back(self, monkeypatch):
        self._clear_keys(monkeypatch)
        monkeypatch.setattr(settings, "addis_ai_api_key", "sk-test")
        manager = ProviderManager()

        class _FailingOllama:
            name = "ollama"

            async def is_available(self):
                return True

            async def chat(self, **kwargs):
                raise RuntimeError("ollama down")

        class _WorkingAddis:
            name = "addis"

            async def is_available(self):
                return True

            async def chat(self, **kwargs):
                return SimpleNamespace(
                    content="answered",
                    model="addis/Addis-፩-አሌፍ",
                    usage={"total_tokens": 3},
                    provider="addis",
                )

        manager._providers = {"ollama": _FailingOllama(), "addis": _WorkingAddis()}
        manager._fallback_chain = ["ollama", "addis"]
        result = await manager.route([{"role": "user", "content": "Hi"}])
        assert result["content"] == "answered"
        assert manager.breakers["ollama"].failure_count == 1
        assert manager.breakers["addis"].failure_count == 0
