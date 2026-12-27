import time
from collections.abc import AsyncGenerator

import structlog

from src.config import get_addis_api_key, settings
from src.llm.circuit_breaker import CircuitBreaker
from src.llm.language import (
    SUPPORTED_ADDIS_LANGUAGES,
    infer_request_language,
    with_language_marker,
)
from src.llm.providers.addis_ai import AddisAIProvider
from src.llm.providers.anthropic_provider import AnthropicProvider
from src.llm.providers.base import LLMProvider
from src.llm.providers.ollama import OllamaProvider
from src.llm.providers.openai_provider import OpenAIProvider
from src.llm.providers.openrouter import OpenRouterProvider
from src.llm.registry import ModelRegistry

logger = structlog.get_logger()


class ProviderManager:
    """Centralized manager for multi-provider LLM routing with fallback chain."""

    def __init__(self):
        self._providers: dict[str, LLMProvider] = {}
        self._fallback_chain: list[str] = []
        self._active_model: str = settings.ollama_chat_model
        # Model that actually served the last successful call, for UI metadata.
        self.last_model: str = ""
        self._registry = ModelRegistry()
        self.breakers: dict[str, CircuitBreaker] = {}
        self._init_providers()

    def _get_breaker(self, name: str) -> CircuitBreaker:
        if name not in self.breakers:
            self.breakers[name] = CircuitBreaker(name)
        return self.breakers[name]

    def _init_providers(self):
        """Initialize all configured providers."""
        ollama = OllamaProvider()
        self._providers["ollama"] = ollama

        # Addis AI sits after Ollama and before OpenRouter when configured.
        if get_addis_api_key():
            self._providers["addis"] = AddisAIProvider()
            self._fallback_chain.append("addis")

        self._providers["openrouter"] = OpenRouterProvider()
        if settings.openrouter_api_key:
            self._fallback_chain.append("openrouter")

        if settings.fallback_provider and settings.fallback_provider.lower() == "openai":
            self._providers["openai"] = OpenAIProvider()
            self._fallback_chain.append("openai")

        if settings.fallback_provider and settings.fallback_provider.lower() == "anthropic":
            self._providers["anthropic"] = AnthropicProvider()
            self._fallback_chain.append("anthropic")

        compat_url = getattr(settings, "provider_openai_compatible_url", None)
        compat_key = getattr(settings, "provider_openai_compatible_api_key", None)
        compat_model = getattr(settings, "provider_openai_compatible_model", None)
        if compat_url and compat_key:
            name = getattr(settings, "provider_openai_compatible_name", "lm-studio")
            self._providers[name] = OpenAIProvider(
                api_key=compat_key, model=compat_model, base_url=compat_url, name=name
            )
            self._fallback_chain.append(name)

        self._fallback_chain = ["ollama"] + self._fallback_chain

    @property
    def active_model(self) -> str:
        return self._active_model

    def set_active_model(self, model: str):
        """Set the preferred model for subsequent requests."""
        self._active_model = model
        logger.info("provider_manager_model_changed", model=model)

    async def list_available_models(self) -> list[dict]:
        """List models across all providers, grouped by provider.
        Each entry includes an `available` flag for the UI to indicate
        whether the provider is configured and ready to use."""
        models = []
        for name, provider in self._providers.items():
            available = await provider.is_available()
            provider_models = await provider.get_available_models()
            for m in provider_models:
                models.append(
                    {
                        "id": f"{name}/{m}",
                        "name": m,
                        "provider": name,
                        "available": available,
                        "is_default": m == settings.ollama_chat_model,
                    }
                )
        return models

    async def get_provider_info(self) -> list[dict]:
        """Get health and info for all providers."""
        infos = []
        for name, provider in self._providers.items():
            info = provider.get_info()
            if name == "ollama":
                info.available_models = await provider.get_available_models()
                info.is_healthy = await provider.check_health()
            infos.append(
                {
                    "name": info.name,
                    "provider_type": info.provider_type,
                    "base_url": info.base_url,
                    "available_models": info.available_models,
                    "is_healthy": info.is_healthy,
                    "is_default": info.is_default,
                }
            )
        return infos

    async def route(
        self,
        messages: list[dict],
        request_type: str = "chat",
        session=None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        preferred_model: str | None = None,
    ) -> dict:
        """Route a request through the provider chain with fallback."""
        start_time = time.monotonic()
        model_to_use = preferred_model or self._active_model
        errors: list[str] = []
        skipped: list[str] = []
        request_language = infer_request_language(messages)

        if "/" not in model_to_use:
            candidate = f"ollama/{model_to_use}"
        else:
            candidate = model_to_use

        preferred_provider = candidate.split("/")[0] if "/" in candidate else "ollama"
        model_name = candidate.split("/", 1)[1]
        ordered_providers = [preferred_provider] + [
            p for p in self._fallback_chain if p != preferred_provider
        ]

        for provider_name in ordered_providers:
            provider = self._providers.get(provider_name)
            if not provider:
                skipped.append(f"{provider_name}: not_configured")
                continue
            breaker = self._get_breaker(provider_name)
            if not breaker.is_available:
                skipped.append(f"{provider_name}: circuit_open")
                continue
            if (
                provider_name == "addis"
                and request_language is not None
                and request_language not in SUPPORTED_ADDIS_LANGUAGES
            ):
                skipped.append(f"{provider_name}: language_unsupported")
                continue
            if not await provider.is_available():
                skipped.append(f"{provider_name}: unavailable")
                continue

            try:
                # Only the preferred provider gets the requested model. Fallback
                # providers keep their own defaults, since a model name is rarely
                # portable across providers.
                provider_model = model_name if provider_name == preferred_provider else None
                provider_messages = (
                    with_language_marker(messages, request_language)
                    if provider_name == "addis" and request_language
                    else messages
                )
                response = await provider.chat(
                    messages=provider_messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    model=provider_model,
                )
                if not response.content.strip():
                    raise RuntimeError(f"{provider_name} returned empty content")
                breaker.record_success()
                latency = int((time.monotonic() - start_time) * 1000)

                self.last_model = response.model
                logger.info(
                    "provider_manager_success",
                    model=response.model,
                    provider=provider_name,
                    latency_ms=latency,
                    request_type=request_type,
                )

                return {
                    "content": response.content,
                    "model": response.model,
                    "confidence": 0.85,
                    "usage": response.usage,
                }
            except NotImplementedError as e:
                skipped.append(f"{provider_name}: language_unsupported")
                logger.debug(
                    "provider_manager_provider_unsupported",
                    provider=provider_name,
                    error_type=type(e).__name__,
                )
                continue
            except Exception as e:
                error_type = type(e).__name__
                errors.append(f"{provider_name}: {error_type}")
                breaker.record_failure()
                logger.warning(
                    "provider_manager_provider_failed",
                    provider=provider_name,
                    error_type=error_type,
                )
                continue

        latency = int((time.monotonic() - start_time) * 1000)
        logger.error(
            "provider_manager_all_failed",
            errors=errors,
            latency_ms=latency,
        )
        if not errors:
            raise ConnectionError(
                f"All LLM providers failed (none was attempted; skipped: {skipped})"
            )
        raise ConnectionError(f"All LLM providers failed. Errors: {'; '.join(errors)}")

    async def route_stream(
        self,
        messages: list[dict],
        request_type: str = "chat",
        temperature: float = 0.7,
        max_tokens: int = 2048,
        preferred_model: str | None = None,
    ) -> AsyncGenerator[str, None]:
        """Stream a response through the provider chain with fallback."""
        model_to_use = preferred_model or self._active_model
        errors: list[str] = []
        skipped: list[str] = []
        request_language = infer_request_language(messages)

        if "/" not in model_to_use:
            candidate = f"ollama/{model_to_use}"
        else:
            candidate = model_to_use

        preferred_provider = candidate.split("/")[0] if "/" in candidate else "ollama"
        model_name = candidate.split("/", 1)[1]
        ordered_providers = [preferred_provider] + [
            p for p in self._fallback_chain if p != preferred_provider
        ]

        emitted_any = False

        for provider_name in ordered_providers:
            provider = self._providers.get(provider_name)
            if not provider:
                skipped.append(f"{provider_name}: not_configured")
                continue
            breaker = self._get_breaker(provider_name)
            if not breaker.is_available:
                skipped.append(f"{provider_name}: circuit_open")
                continue
            if (
                provider_name == "addis"
                and request_language is not None
                and request_language not in SUPPORTED_ADDIS_LANGUAGES
            ):
                skipped.append(f"{provider_name}: language_unsupported")
                continue
            if not await provider.is_available():
                skipped.append(f"{provider_name}: unavailable")
                continue

            emitted = 0
            try:
                # Only the preferred provider gets the requested model. Fallback
                # providers keep their own defaults, since a model name is rarely
                # portable across providers.
                provider_model = model_name if provider_name == preferred_provider else None
                provider_messages = (
                    with_language_marker(messages, request_language)
                    if provider_name == "addis" and request_language
                    else messages
                )
                async for token in provider.chat_stream(
                    messages=provider_messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    model=provider_model,
                ):
                    emitted += 1
                    emitted_any = True
                    yield token
                if emitted == 0:
                    raise RuntimeError(f"{provider_name} stream returned no tokens")
                stream_model = (
                    provider_model
                    or getattr(provider, "_model", None)
                    or getattr(provider, "_default_model", None)
                    or ""
                )
                self.last_model = (
                    f"{provider_name}/{stream_model}" if stream_model else provider_name
                )
                breaker.record_success()
                return  # success
            except NotImplementedError as e:
                skipped.append(f"{provider_name}: language_unsupported")
                logger.debug(
                    "provider_manager_stream_unsupported",
                    provider=provider_name,
                    error_type=type(e).__name__,
                )
                continue
            except Exception as e:
                error_type = type(e).__name__
                errors.append(f"stream {provider_name}: {error_type}")
                breaker.record_failure()
                logger.warning(
                    "provider_manager_stream_failed",
                    provider=provider_name,
                    error_type=error_type,
                )
                if emitted:
                    # Part of the answer already reached the client; retrying
                    # would duplicate or corrupt it.
                    raise RuntimeError(f"LLM stream failed ({error_type})") from None
                continue

        if not emitted_any:
            # Some providers (notably free-model routers) can return an empty
            # stream. Fall back to a non-streaming completion so the user still
            # gets an answer.
            try:
                result = await self.route(
                    messages=messages,
                    request_type=request_type,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    preferred_model=preferred_model,
                )
            except Exception as e:
                error_type = type(e).__name__
                errors.append(f"non-streaming: {error_type}")
                logger.warning("non_streaming_fallback_failed", error_type=error_type)
            else:
                if result.get("content", "").strip():
                    yield result["content"]
                    return

        if not errors:
            raise ConnectionError(
                f"All LLM providers failed for streaming (none was attempted; skipped: {skipped})"
            )
        raise ConnectionError(
            f"All LLM providers failed for streaming. Errors: {'; '.join(errors)}"
        )

    async def check_health(self) -> dict:
        """Check health of all providers."""
        health = {}
        for name, provider in self._providers.items():
            health[name] = {
                "healthy": await provider.check_health(),
                "models": await provider.get_available_models(),
            }
        return health

    async def refresh_models(self):
        """Refresh Ollama model cache across all providers."""
        await self._registry.refresh()
        for provider in self._providers.values():
            if hasattr(provider, "_available_models"):
                provider._available_models = None

    async def close(self):
        for provider in self._providers.values():
            if hasattr(provider, "close"):
                await provider.close()
        await self._registry.close()
