"""Addis AI LLM provider (``Addis-፩-አሌፍ``).

Contract (verified against docs, 2026):
- POST ``{base_url}/api/v1/chat_generate`` with header ``x-api-key``.
- Body: ``prompt``, ``target_language`` ("am"/"om"), optional
  ``conversation_history`` (``[{"role": "user"|"assistant", "parts":
  [{"text": "..."}]}]``), ``system``, ``generation_config``
  (``temperature``, ``maxOutputTokens``) and ``stream: true`` for incremental
  text. The model is stateless, so conversation history is sent explicitly.
- Non-stream response: ``response_text``, ``finish_reason``,
  ``usage_metadata`` and ``modelVersion``.
"""

import json
from collections.abc import AsyncGenerator

import httpx
import structlog

from src.config import get_addis_api_key, get_addis_base_url, settings
from src.llm.language import LANGUAGE_MARKER_PREFIX
from src.llm.providers.base import ChatResponse, LLMProvider, ProviderInfo, UsageInfo

logger = structlog.get_logger()

ADDIS_CHAT_ENDPOINT = "/api/v1/chat_generate"

# Accepted aliases mapped to the canonical model id.
_MODEL_ALIASES = {
    "Addis-፩-አሌፍ": "Addis-፩-አሌፍ",
    "addis-alef": "Addis-፩-አሌፍ",
    "addis-1-alef": "Addis-፩-አሌፍ",
    "addis-alef-v2": "Addis-፩-አሌፍ",
}


def _content_text(content: object) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            else:
                parts.append(str(item))
        return "".join(parts)
    return str(content)


def _build_request_payload(
    messages: list[dict],
    temperature: float,
    max_tokens: int,
    target_language: str,
) -> dict:
    """Convert OpenAI-style messages into Addis' stateless request shape."""
    system_parts: list[str] = []
    rendered: list[dict] = []

    for msg in messages:
        role = msg.get("role", "user")
        text = _content_text(msg.get("content", ""))
        if role == "system":
            if text.startswith("__model__:"):
                continue
            if text.startswith(LANGUAGE_MARKER_PREFIX):
                marker_language = text.split(":", 1)[1].strip().lower()
                if marker_language in ("am", "om"):
                    target_language = marker_language
                    continue
                raise NotImplementedError(
                    "Addis AI supports Amharic and Afaan Oromo only "
                    f"({marker_language or 'unspecified'} requested)"
                )
            if text:
                system_parts.append(text)
            continue
        if role not in {"user", "assistant"}:
            continue
        rendered.append({"role": role, "parts": [{"text": text}]})

    last_user_index = next(
        (index for index in range(len(rendered) - 1, -1, -1) if rendered[index]["role"] == "user"),
        None,
    )
    if last_user_index is None:
        prompt = ""
        history: list[dict] = rendered
    else:
        prompt = rendered[last_user_index]["parts"][0]["text"]
        history = rendered[:last_user_index]

    payload: dict = {
        "prompt": prompt,
        "target_language": target_language,
        "generation_config": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        },
    }
    if history:
        payload["conversation_history"] = history
    if system_parts:
        payload["system"] = "\n\n".join(system_parts)
    return payload


def _extract_text(data: dict) -> str:
    """Extract text from either documented or SDK-shaped stream events."""
    for key in ("response_text", "text", "delta"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    content = data.get("content")
    if isinstance(content, str) and content:
        return content
    if isinstance(content, dict):
        parts = content.get("parts") or []
        if isinstance(parts, list):
            texts = [
                str(part.get("text", ""))
                for part in parts
                if isinstance(part, dict) and part.get("text")
            ]
            if texts:
                return "".join(texts)
    candidates = data.get("candidates")
    if isinstance(candidates, list) and candidates:
        first = candidates[0]
        if isinstance(first, dict):
            cand_content = first.get("content") or {}
            parts = cand_content.get("parts") or []
            if isinstance(parts, list):
                texts = [
                    str(part.get("text", ""))
                    for part in parts
                    if isinstance(part, dict) and part.get("text")
                ]
                if texts:
                    return "".join(texts)
    return ""


def _parse_stream_line(line: str) -> str:
    """Parse one SSE/NDJSON stream line and return its text ('' if none)."""
    raw = line.strip()
    if not raw:
        return ""
    if raw.startswith("event:") or raw.startswith(":"):
        return ""
    if raw.startswith("data:"):
        raw = raw[5:].strip()
    if not raw or raw == "[DONE]":
        return ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error")
    if error:
        code = ""
        if isinstance(error, dict):
            code = str(error.get("code") or error.get("status") or "")
        logger.warning("addis_ai_stream_error_event", error_code=code or "unknown")
        raise RuntimeError("Addis AI stream error")
    return _extract_text(payload)


class AddisAIProvider(LLMProvider):
    """Addis AI provider for Amharic/Afaan Oromo chat generation."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        default_model: str | None = None,
    ):
        self.base_url = (base_url or get_addis_base_url()).rstrip("/")
        self.api_key = api_key if api_key is not None else get_addis_api_key()
        self._default_model = default_model or settings.addis_ai_chat_model
        self._available_models: list[str] | None = None
        self._healthy: bool | None = None
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["x-api-key"] = self.api_key
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(120.0, connect=10.0),
            headers=headers,
        )

    @property
    def name(self) -> str:
        return "addis"

    def _resolve_model(self, messages: list[dict], model: str | None = None) -> str:
        selected = model or ""
        if not selected:
            for msg in messages:
                if msg.get("role") == "system" and str(msg.get("content", "")).startswith(
                    "__model__:"
                ):
                    selected = str(msg["content"]).split(":", 1)[1]
                    break
        selected = selected or self._default_model
        if selected.startswith("addis/"):
            selected = selected.split("/", 1)[1]
        return _MODEL_ALIASES.get(selected, selected)

    def _api_model(self) -> str:
        # The chat_generate contract does not take a model field; all requests
        # target the configured Addis LLM. Kept for response metadata/listing.
        return _MODEL_ALIASES.get(self._default_model, self._default_model)

    def _target_language(self) -> str:
        lang = (getattr(settings, "addis_ai_target_language", "am") or "am").lower()
        return "om" if lang.startswith("om") else "am"

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    async def chat(
        self,
        messages: list[dict],
        temperature: float = 0.7,
        max_tokens: int = 2048,
        model: str | None = None,
    ) -> ChatResponse:
        if not self.api_key:
            raise RuntimeError("ADDIS_AI_API_KEY not configured")

        api_model = self._resolve_model(messages, model)
        payload = _build_request_payload(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            target_language=self._target_language(),
        )
        response = await self._client.post(
            f"{self.base_url}{ADDIS_CHAT_ENDPOINT}",
            headers=self._headers(),
            json=payload,
        )
        if not (200 <= response.status_code < 300):
            logger.error("addis_ai_chat_failed", status=response.status_code)
            raise RuntimeError(f"Addis AI chat failed: {response.status_code}")

        result = response.json()
        root = result.get("data") if isinstance(result.get("data"), dict) else result
        if not isinstance(root, dict):
            root = result
        content = root.get("response_text") or root.get("text") or _extract_text(root)
        usage_meta = root.get("usage_metadata") or result.get("usage_metadata") or {}
        usage = UsageInfo(
            total_tokens=int(usage_meta.get("total_token_count", 0) or 0),
            prompt_tokens=int(usage_meta.get("prompt_token_count", 0) or 0),
            completion_tokens=int(usage_meta.get("candidates_token_count", 0) or 0),
        )
        served_model = (
            root.get("modelVersion")
            or root.get("model_version")
            or result.get("modelVersion")
            or api_model
        )
        return ChatResponse(
            content=str(content or ""),
            model=f"addis/{served_model}",
            usage=usage,
            provider="addis",
        )

    async def chat_stream(
        self,
        messages: list[dict],
        temperature: float = 0.7,
        max_tokens: int = 2048,
        model: str | None = None,
    ) -> AsyncGenerator[str, None]:
        if not self.api_key:
            raise RuntimeError("ADDIS_AI_API_KEY not configured")

        payload = _build_request_payload(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            target_language=self._target_language(),
        )
        payload["stream"] = True

        async with self._client.stream(
            "POST",
            f"{self.base_url}{ADDIS_CHAT_ENDPOINT}",
            headers=self._headers(),
            json=payload,
        ) as response:
            status_code = getattr(response, "status_code", 200)
            if not (200 <= status_code < 300):
                raise RuntimeError(f"Addis AI stream failed: {status_code}")
            async for line in response.aiter_lines():
                text = _parse_stream_line(line)
                if text:
                    yield text

    async def is_available(self) -> bool:
        available = bool(self.api_key)
        self._healthy = available if self._healthy is None else self._healthy
        return available

    async def get_available_models(self) -> list[str]:
        if self._available_models is None:
            self._available_models = [self._api_model()]
        return list(self._available_models)

    async def check_health(self) -> bool:
        if not self.api_key:
            self._healthy = False
            return False
        try:
            response = await self._client.post(
                f"{self.base_url}{ADDIS_CHAT_ENDPOINT}",
                headers=self._headers(),
                json={
                    "prompt": "ping",
                    "target_language": self._target_language(),
                    "generation_config": {"maxOutputTokens": 1},
                },
                timeout=10.0,
            )
            self._healthy = 200 <= response.status_code < 300
            return self._healthy
        except Exception as exc:
            logger.debug("addis_ai_health_failed", error_type=type(exc).__name__)
            self._healthy = False
            return False

    def get_info(self) -> ProviderInfo:
        return ProviderInfo(
            name="addis",
            provider_type="addis",
            base_url=self.base_url,
            available_models=self._available_models or [self._api_model()],
            is_healthy=bool(self._healthy),
            is_default=False,
        )

    async def close(self):
        await self._client.aclose()
