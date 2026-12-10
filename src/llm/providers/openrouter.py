import asyncio
from collections.abc import AsyncGenerator

import httpx
import structlog
from openai import AsyncOpenAI

from src.config import DEFAULT_OPENROUTER_MODEL, settings
from src.llm.providers.base import ChatResponse, UsageInfo
from src.llm.providers.openai_provider import OpenAIProvider

logger = structlog.get_logger()

# Free chat models known to work with this account. Used when the selected
# model is rate-limited or needs credits (402/429). Avoid OpenRouter's
# auto-router here: it can select non-chat free models (e.g. music generation)
# that return empty content.
FREE_FALLBACK_CHAIN = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "google/gemma-4-26b-a4b-it:free",
)
FREE_FALLBACK_MODEL = FREE_FALLBACK_CHAIN[0]

# Backoff for upstream 429s. OpenRouter's shared free pool clears quickly.
_RETRY_DELAYS = (2.0, 5.0)


def _status_code(exc: Exception) -> int | None:
    return getattr(exc, "status_code", None)


class OpenRouterProvider(OpenAIProvider):
    _OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"

    def __init__(self):
        self._name = "openrouter"
        self._api_key = settings.openrouter_api_key or ""
        self._model = settings.openrouter_default_model or DEFAULT_OPENROUTER_MODEL
        self._base_url = settings.openrouter_base_url
        self._client: AsyncOpenAI | None = None
        self._healthy: bool | None = None
        self._available_models: list[str] | None = None
        self._extra_headers = {
            "HTTP-Referer": "https://ethiobio.ai",
            "X-Title": "EthioSci",
        }

    def _candidates(self, selected_model: str) -> list[str]:
        return [selected_model] + [
            model for model in FREE_FALLBACK_CHAIN if model != selected_model
        ]

    async def chat(
        self,
        messages: list[dict],
        temperature: float = 0.7,
        max_tokens: int = 2048,
        model: str | None = None,
    ) -> ChatResponse:
        client = self._get_client()
        selected_model = model or self._model
        last_exc: Exception | None = None

        for candidate in self._candidates(selected_model):
            for attempt in range(len(_RETRY_DELAYS) + 1):
                if attempt:
                    await asyncio.sleep(_RETRY_DELAYS[attempt - 1])
                try:
                    response = await client.chat.completions.create(
                        model=candidate,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        extra_headers=self._extra_headers,
                    )
                except Exception as exc:
                    last_exc = exc
                    status = _status_code(exc)
                    if status == 429 and attempt < len(_RETRY_DELAYS):
                        logger.warning(
                            "openrouter_rate_limited_retrying",
                            model=candidate,
                            attempt=attempt + 1,
                        )
                        continue
                    if status in (402, 429) and candidate != FREE_FALLBACK_MODEL:
                        logger.warning(
                            "openrouter_model_unavailable_trying_free_fallback",
                            model=candidate,
                            status_code=status,
                        )
                        break
                    raise

                content = response.choices[0].message.content or ""
                if content.strip():
                    usage: UsageInfo = {
                        "total_tokens": response.usage.total_tokens if response.usage else 0
                    }
                    return ChatResponse(
                        content=content,
                        model=f"{self._name}/{candidate}",
                        usage=usage,
                        provider=self._name,
                    )

                last_exc = RuntimeError(
                    f"OpenRouter model {candidate} returned empty content"
                )
                logger.warning("openrouter_empty_content", model=candidate)
                break

        if last_exc:
            raise last_exc
        raise RuntimeError("OpenRouter returned empty content")

    async def generate_embedding(self, text: str) -> list[float]:
        embeddings = await self.generate_embeddings([text])
        return embeddings[0]

    async def generate_embeddings(self, texts: list[str]) -> list[list[float]]:
        client = self._get_client()
        response = await client.embeddings.create(
            model=settings.openrouter_embed_model,
            input=texts,
            encoding_format="float",
            extra_headers=self._extra_headers,
        )
        ordered = sorted(response.data, key=lambda item: item.index)
        return [item.embedding for item in ordered]

    async def chat_stream(
        self,
        messages: list[dict],
        temperature: float = 0.7,
        max_tokens: int = 2048,
        model: str | None = None,
    ) -> AsyncGenerator[str, None]:
        client = self._get_client()
        selected_model = model or self._model
        last_exc: Exception | None = None

        for candidate in self._candidates(selected_model):
            for attempt in range(len(_RETRY_DELAYS) + 1):
                if attempt:
                    await asyncio.sleep(_RETRY_DELAYS[attempt - 1])
                try:
                    stream = await client.chat.completions.create(
                        model=candidate,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        extra_headers=self._extra_headers,
                        stream=True,
                    )
                except Exception as exc:
                    last_exc = exc
                    status = _status_code(exc)
                    if status == 429 and attempt < len(_RETRY_DELAYS):
                        logger.warning(
                            "openrouter_rate_limited_retrying",
                            model=candidate,
                            attempt=attempt + 1,
                        )
                        continue
                    if status in (402, 429) and candidate != FREE_FALLBACK_MODEL:
                        logger.warning(
                            "openrouter_model_unavailable_trying_free_fallback",
                            model=candidate,
                            status_code=status,
                        )
                        break
                    raise

                emitted = 0
                try:
                    async for chunk in stream:
                        delta = chunk.choices[0].delta if chunk.choices else None
                        if delta and delta.content:
                            emitted += 1
                            yield delta.content
                except Exception as exc:
                    if emitted:
                        raise
                    last_exc = exc
                    logger.warning(
                        "openrouter_stream_failed_before_output",
                        model=candidate,
                        error=str(exc),
                    )
                    break

                if emitted:
                    return
                last_exc = RuntimeError(f"OpenRouter model {candidate} returned empty stream")
                logger.warning("openrouter_empty_stream", model=candidate)
                break

        if last_exc:
            raise last_exc
        raise RuntimeError("OpenRouter returned empty stream")

    async def is_available(self) -> bool:
        available = bool(self._api_key)
        self._healthy = available
        return available

    async def get_available_models(self) -> list[str]:
        if self._available_models is not None:
            return self._available_models
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(self._OPENROUTER_MODELS_URL)
                if resp.is_success:
                    data = resp.json()
                    free_models = [
                        m["id"]
                        for m in data.get("data", [])
                        if m.get("pricing", {}).get("prompt") == "0"
                    ]
                    self._available_models = sorted(free_models)
                    logger.info(
                        "openrouter_models_discovered",
                        total=len(data.get("data", [])),
                        free=len(self._available_models),
                    )
                    return self._available_models
        except Exception as e:
            logger.warning("openrouter_models_fetch_failed", error=str(e))
        self._available_models = []
        return self._available_models

    async def check_health(self) -> bool:
        if not self._api_key:
            self._healthy = False
            return False
        try:
            client = self._get_client()
            await client.models.list()
            self._healthy = True
            return True
        except Exception:
            self._healthy = False
            return False
