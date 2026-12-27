from unittest.mock import AsyncMock, MagicMock

import pytest

from src.llm.ollama_client import OllamaClient
from src.llm.router import ModelRouter


@pytest.mark.asyncio
async def test_ollama_chat_success():
    client = OllamaClient(base_url="http://test:11434", model="test-model")
    client.client = AsyncMock()
    import httpx

    mock_response = AsyncMock(spec=httpx.Response)
    mock_response.json = MagicMock(
        return_value={
            "message": {"content": "Test biology answer"},
            "eval_count": 50,
            "prompt_eval_count": 30,
        }
    )
    client.client.post.return_value = mock_response

    result = await client.chat([{"role": "user", "content": "What is a cell?"}])
    assert result["content"] == "Test biology answer"
    assert "model" in result
    assert "usage" in result
    await client.close()


@pytest.mark.asyncio
async def test_ollama_connection_error():
    client = OllamaClient(base_url="http://nonexistent:11434", model="test-model")
    client.client = AsyncMock()
    client.client.post.side_effect = ConnectionError("Connection refused")

    with pytest.raises(ConnectionError):
        await client.chat([{"role": "user", "content": "test"}])
    await client.close()


@pytest.mark.asyncio
async def test_router_low_confidence_fallback():
    router = ModelRouter()
    router._manager = AsyncMock()
    router._manager.route.return_value = {
        "content": "I'm not sure about the answer",
        "model": "ollama/test",
        "usage": {"total_tokens": 20},
    }

    result = await router.route(
        messages=[{"role": "user", "content": "test"}],
        request_type="test",
    )
    assert "I'm not sure" in result["content"]
    assert result["confidence"] == 0.3


@pytest.mark.asyncio
async def test_router_ollama_down_fallback():
    router = ModelRouter()
    router._manager = AsyncMock()
    router._manager.route.side_effect = ConnectionError("Ollama down")

    with pytest.raises(ConnectionError):
        await router.route(
            messages=[{"role": "user", "content": "test"}],
            request_type="test",
        )


@pytest.mark.asyncio
async def test_ollama_provider_chat():
    from src.llm.providers.ollama import OllamaProvider

    provider = OllamaProvider(base_url="http://test:11434", default_model="test-model")
    provider._client = AsyncMock()
    import httpx

    mock_response = AsyncMock(spec=httpx.Response)
    mock_response.json = MagicMock(
        return_value={
            "message": {"content": "Test response"},
            "eval_count": 50,
            "prompt_eval_count": 30,
        }
    )
    provider._client.post.return_value = mock_response

    result = await provider.chat([{"role": "user", "content": "test"}])
    assert result.content == "Test response"
    assert result.model == "ollama/test-model"
    assert result.provider == "ollama"
    await provider.close()


@pytest.mark.asyncio
async def test_ollama_provider_list_models():
    from src.llm.providers.ollama import OllamaProvider

    provider = OllamaProvider(base_url="http://test:11434")
    provider._client = AsyncMock()
    import httpx

    mock_response = AsyncMock(spec=httpx.Response)
    mock_response.is_success = True
    mock_response.json = MagicMock(
        return_value={"models": [{"name": "llama3.2:3b"}, {"name": "gemma4:31b-cloud"}]}
    )
    provider._client.get.return_value = mock_response

    models = await provider.get_available_models()
    assert models == ["llama3.2:3b", "gemma4:31b-cloud"]
    await provider.close()


@pytest.mark.asyncio
async def test_provider_manager_fallback_chain():
    from src.llm.manager import ProviderManager

    manager = ProviderManager()
    assert "ollama" in manager._providers
    assert "ollama" in manager._fallback_chain


@pytest.mark.asyncio
async def test_provider_manager_set_active_model():
    from src.llm.manager import ProviderManager

    manager = ProviderManager()
    manager.set_active_model("gemma4:31b-cloud")
    assert manager.active_model == "gemma4:31b-cloud"


@pytest.mark.asyncio
async def test_model_registry_discovery():
    from src.llm.registry import ModelRegistry

    registry = ModelRegistry(base_url="http://test:11434")
    registry._client = AsyncMock()
    import httpx

    mock_response = AsyncMock(spec=httpx.Response)
    mock_response.is_success = True
    mock_response.json = MagicMock(
        return_value={"models": [{"name": "model1"}, {"name": "model2"}]}
    )
    registry._client.get.return_value = mock_response

    models = await registry.list_ollama_models()
    assert models == ["model1", "model2"]
    models2 = await registry.list_ollama_models()
    assert models2 == ["model1", "model2"]
    await registry.close()


@pytest.mark.asyncio
async def test_router_backward_compat():
    from src.llm.router import ModelRouter

    router = ModelRouter()
    router._manager = AsyncMock()
    router._manager.route.return_value = {
        "content": "Test response",
        "model": "ollama/test",
        "usage": {"total_tokens": 50},
    }

    result = await router.route(
        messages=[{"role": "user", "content": "test"}],
        request_type="test",
    )
    assert result["content"] == "Test response"
    assert result["model"] == "ollama/test"
    await router.close()


class _RecordingProvider:
    """Minimal provider that records the model passed on each call."""

    def __init__(
        self,
        name: str = "openrouter",
        fail: bool = False,
        stream_tokens: list[str] | None = None,
        chat_content: str | None = None,
    ):
        self.name = name
        self.fail = fail
        self.stream_tokens = stream_tokens
        self.chat_content = chat_content
        self.chat_models: list[str | None] = []
        self.stream_models: list[str | None] = []

    async def is_available(self) -> bool:
        return True

    async def chat(self, messages, temperature=0.7, max_tokens=2048, model=None):
        from src.llm.providers.base import ChatResponse, UsageInfo

        self.chat_models.append(model)
        if self.fail:
            raise ConnectionError(f"{self.name} down")
        content = self.chat_content if self.chat_content is not None else f"answer from {self.name}"
        return ChatResponse(
            content=content,
            model=f"{self.name}/{model or 'default'}",
            usage=UsageInfo(),
            provider=self.name,
        )

    async def chat_stream(self, messages, temperature=0.7, max_tokens=2048, model=None):
        self.stream_models.append(model)
        if self.fail:
            raise ConnectionError(f"{self.name} down")
        tokens = (
            self.stream_tokens
            if self.stream_tokens is not None
            else [f"answer from {self.name}"]
        )
        for token in tokens:
            yield token

    async def get_available_models(self):
        return []

    async def check_health(self):
        return True

    def get_info(self):
        from src.llm.providers.base import ProviderInfo

        return ProviderInfo(name=self.name, provider_type="test", base_url="")


@pytest.mark.asyncio
async def test_provider_manager_passes_selected_model_to_preferred_provider():
    from src.llm.manager import ProviderManager

    manager = ProviderManager()
    provider = _RecordingProvider("openrouter")
    manager._providers = {"openrouter": provider}
    manager._fallback_chain = ["openrouter"]
    manager._active_model = "openrouter/google/gemma-4-26b-a4b-it:free"

    result = await manager.route([{"role": "user", "content": "hi"}])

    assert provider.chat_models == ["google/gemma-4-26b-a4b-it:free"]
    assert result["model"] == "openrouter/google/gemma-4-26b-a4b-it:free"
    assert manager.last_model == "openrouter/google/gemma-4-26b-a4b-it:free"


@pytest.mark.asyncio
async def test_provider_manager_fallback_uses_provider_default_model():
    from src.llm.manager import ProviderManager

    manager = ProviderManager()
    primary = _RecordingProvider("openrouter", fail=True)
    fallback = _RecordingProvider("ollama")
    manager._providers = {"openrouter": primary, "ollama": fallback}
    manager._fallback_chain = ["openrouter", "ollama"]
    manager._active_model = "openrouter/google/gemma-4-26b-a4b-it:free"

    result = await manager.route([{"role": "user", "content": "hi"}])

    assert primary.chat_models == ["google/gemma-4-26b-a4b-it:free"]
    assert fallback.chat_models == [None]
    assert result["content"] == "answer from ollama"


@pytest.mark.asyncio
async def test_provider_manager_reports_every_provider_error():
    from src.llm.manager import ProviderManager

    manager = ProviderManager()
    manager._providers = {
        "openrouter": _RecordingProvider("openrouter", fail=True),
        "ollama": _RecordingProvider("ollama", fail=True),
    }
    manager._fallback_chain = ["openrouter", "ollama"]
    manager._active_model = "openrouter/google/gemma-4-26b-a4b-it:free"

    with pytest.raises(ConnectionError) as excinfo:
        await manager.route([{"role": "user", "content": "hi"}])

    message = str(excinfo.value)
    # Provider exception details are sanitized (they may contain secrets/PII),
    # but every failed provider is still named with its error type.
    assert "openrouter: ConnectionError" in message
    assert "ollama: ConnectionError" in message


@pytest.mark.asyncio
async def test_provider_manager_route_stream_passes_selected_model():
    from src.llm.manager import ProviderManager

    manager = ProviderManager()
    provider = _RecordingProvider("openrouter")
    manager._providers = {"openrouter": provider}
    manager._fallback_chain = ["openrouter"]
    manager._active_model = "openrouter/google/gemma-4-26b-a4b-it:free"

    tokens = [token async for token in manager.route_stream([{"role": "user", "content": "hi"}])]

    assert tokens == ["answer from openrouter"]
    assert provider.stream_models == ["google/gemma-4-26b-a4b-it:free"]
    assert manager.last_model == "openrouter/google/gemma-4-26b-a4b-it:free"


@pytest.mark.asyncio
async def test_route_stream_falls_back_when_provider_streams_nothing():
    from src.llm.manager import ProviderManager

    manager = ProviderManager()
    empty = _RecordingProvider("openrouter", stream_tokens=[])
    fallback = _RecordingProvider("ollama")
    manager._providers = {"openrouter": empty, "ollama": fallback}
    manager._fallback_chain = ["openrouter", "ollama"]
    manager._active_model = "openrouter/google/gemma-4-26b-a4b-it:free"

    tokens = [token async for token in manager.route_stream([{"role": "user", "content": "hi"}])]

    assert tokens == ["answer from ollama"]
    assert empty.stream_models == ["google/gemma-4-26b-a4b-it:free"]
    assert fallback.stream_models == [None]


@pytest.mark.asyncio
async def test_route_stream_uses_non_streaming_fallback_when_all_streams_empty():
    from src.llm.manager import ProviderManager

    manager = ProviderManager()
    provider = _RecordingProvider(
        "openrouter",
        stream_tokens=[],
        chat_content="non-streaming answer",
    )
    manager._providers = {"openrouter": provider}
    manager._fallback_chain = ["openrouter"]
    manager._active_model = "openrouter/openrouter/free"

    tokens = [token async for token in manager.route_stream([{"role": "user", "content": "hi"}])]

    assert tokens == ["non-streaming answer"]
    assert provider.chat_models == ["openrouter/free"]


@pytest.mark.asyncio
async def test_route_skips_empty_content():
    from src.llm.manager import ProviderManager

    manager = ProviderManager()
    empty = _RecordingProvider("openrouter", chat_content="")
    fallback = _RecordingProvider("ollama")
    manager._providers = {"openrouter": empty, "ollama": fallback}
    manager._fallback_chain = ["openrouter", "ollama"]
    manager._active_model = "openrouter/openrouter/free"

    result = await manager.route([{"role": "user", "content": "hi"}])

    assert result["content"] == "answer from ollama"
    assert empty.chat_models == ["openrouter/free"]


@pytest.mark.asyncio
async def test_openrouter_provider_honors_model_override():
    from src.llm.providers.openrouter import OpenRouterProvider

    provider = OpenRouterProvider()
    provider._client = AsyncMock()
    response = MagicMock()
    response.choices = [MagicMock()]
    response.choices[0].message.content = "answer"
    response.usage.total_tokens = 12
    provider._client.chat.completions.create = AsyncMock(return_value=response)

    result = await provider.chat(
        [{"role": "user", "content": "hi"}],
        model="google/gemma-4-26b-a4b-it:free",
    )

    kwargs = provider._client.chat.completions.create.await_args.kwargs
    assert kwargs["model"] == "google/gemma-4-26b-a4b-it:free"
    assert result.model == "openrouter/google/gemma-4-26b-a4b-it:free"


class _ProviderStatusError(Exception):
    def __init__(self, status_code: int):
        super().__init__(f"status {status_code}")
        self.status_code = status_code


@pytest.mark.asyncio
async def test_openrouter_retries_same_model_on_rate_limit():
    from src.llm.providers.openrouter import OpenRouterProvider

    provider = OpenRouterProvider()
    provider._client = AsyncMock()
    response = MagicMock()
    response.choices = [MagicMock()]
    response.choices[0].message.content = "answer"
    response.usage.total_tokens = 12
    provider._client.chat.completions.create = AsyncMock(
        side_effect=[_ProviderStatusError(429), response]
    )

    result = await provider.chat(
        [{"role": "user", "content": "hi"}],
        model="google/gemma-4-26b-a4b-it:free",
    )

    calls = provider._client.chat.completions.create.await_args_list
    assert [call.kwargs["model"] for call in calls] == [
        "google/gemma-4-26b-a4b-it:free",
        "google/gemma-4-26b-a4b-it:free",
    ]
    assert result.model == "openrouter/google/gemma-4-26b-a4b-it:free"


@pytest.mark.asyncio
async def test_openrouter_falls_back_to_known_free_model_on_402():
    from src.llm.providers.openrouter import FREE_FALLBACK_MODEL, OpenRouterProvider

    provider = OpenRouterProvider()
    provider._client = AsyncMock()
    response = MagicMock()
    response.choices = [MagicMock()]
    response.choices[0].message.content = "answer"
    response.usage.total_tokens = 12
    provider._client.chat.completions.create = AsyncMock(
        side_effect=[_ProviderStatusError(402), response]
    )

    result = await provider.chat(
        [{"role": "user", "content": "hi"}],
        model="google/gemma-4-31b-it:free",
    )

    calls = provider._client.chat.completions.create.await_args_list
    assert [call.kwargs["model"] for call in calls] == [
        "google/gemma-4-31b-it:free",
        FREE_FALLBACK_MODEL,
    ]
    assert result.model == f"openrouter/{FREE_FALLBACK_MODEL}"


@pytest.mark.asyncio
async def test_openrouter_does_not_retry_non_capacity_error():
    from src.llm.providers.openrouter import OpenRouterProvider

    provider = OpenRouterProvider()
    provider._client = AsyncMock()
    provider._client.chat.completions.create = AsyncMock(
        side_effect=_ProviderStatusError(400)
    )

    with pytest.raises(_ProviderStatusError):
        await provider.chat(
            [{"role": "user", "content": "hi"}],
            model="google/gemma-4-26b-a4b-it:free",
        )

    assert provider._client.chat.completions.create.await_count == 1


@pytest.mark.asyncio
async def test_anthropic_provider_honors_model_override():
    from src.llm.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider(api_key="test", model="default-model")
    provider._client = MagicMock()
    response = MagicMock()
    response.content = []
    response.usage.input_tokens = 3
    response.usage.output_tokens = 4
    provider._client.messages.create = AsyncMock(return_value=response)

    await provider.chat([{"role": "user", "content": "hi"}], model="claude-test")

    kwargs = provider._client.messages.create.await_args.kwargs
    assert kwargs["model"] == "claude-test"


def test_openrouter_defaults_to_free_model_when_unset(monkeypatch):
    from src.config import DEFAULT_OPENROUTER_MODEL, settings
    from src.llm.providers.openrouter import OpenRouterProvider

    monkeypatch.setattr(settings, "openrouter_default_model", "")
    provider = OpenRouterProvider()

    assert provider._model == DEFAULT_OPENROUTER_MODEL
    assert DEFAULT_OPENROUTER_MODEL.endswith(":free") or DEFAULT_OPENROUTER_MODEL == "openrouter/free"


@pytest.mark.asyncio
async def test_ollama_provider_honors_model_override():
    from src.llm.providers.ollama import OllamaProvider

    provider = OllamaProvider(base_url="http://test:11434", default_model="default-model")
    provider._client = AsyncMock()
    import httpx

    mock_response = AsyncMock(spec=httpx.Response)
    mock_response.json = MagicMock(
        return_value={
            "message": {"content": "ok"},
            "eval_count": 1,
            "prompt_eval_count": 2,
        }
    )
    provider._client.post.return_value = mock_response

    result = await provider.chat([{"role": "user", "content": "hi"}], model="chosen-model")

    kwargs = provider._client.post.await_args.kwargs
    assert kwargs["json"]["model"] == "chosen-model"
    assert result.model == "ollama/chosen-model"
    await provider.close()
