"""Addis AI realtime audio client (``አሌፍ-1.2-realtime-audio``).

WebSocket protocol (verified from docs):
- URL ``wss://relay.addisassistant.com/ws?apiKey=<key>``.
- Input: PCM16 LE, 16 kHz mono, sent as JSON envelopes
  ``{"data": <base64>, "mimeType": "audio/pcm;rate=16000"}``.
- Output: PCM16 mono (typically 24 kHz) base64 under
  ``serverContent.modelTurn.parts[*].inlineData.data``.
- Handshake: wait for ``{"setupComplete": true}`` or a status message
  ``Ready to start conversation`` before streaming.
- Turn end: ``serverContent.turnComplete`` (with optional usage metadata).
- Errors: ``{"error": {"message", "status", "timestamp"}}``.

Short-lived WebSocket auth is not documented yet, so the API key is passed
as the ``apiKey`` query parameter as documented.
"""

import asyncio
import base64
import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import quote

import structlog

from src.config import get_addis_api_key, settings

logger = structlog.get_logger(__name__)

try:  # pragma: no cover - availability depends on the deployment image
    import websockets
except ImportError:  # pragma: no cover
    websockets = None  # type: ignore[assignment]

DEFAULT_REALTIME_URL = "wss://relay.addisassistant.com/ws"


@dataclass
class RealtimeEvent:
    """One decoded server event from the realtime WebSocket."""

    audio: bytes = b""
    text: str = ""
    turn_complete: bool = False
    setup_complete: bool = False
    usage: dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    raw: dict[str, Any] = field(default_factory=dict)


def build_realtime_url(
    api_key: Optional[str] = None,
    url: Optional[str] = None,
) -> str:
    """Build the authenticated WebSocket URL."""
    key = api_key if api_key is not None else get_addis_api_key()
    if not key:
        raise RuntimeError("ADDIS_API_KEY not configured")
    base = (
        url
        or getattr(settings, "addis_ai_realtime_url", DEFAULT_REALTIME_URL)
        or DEFAULT_REALTIME_URL
    )
    separator = "&" if "?" in base else "?"
    return f"{base}{separator}apiKey={quote(key, safe='')}"


def encode_audio_chunk(
    pcm16_bytes: bytes,
    sample_rate: int = 16000,
) -> str:
    """Encode a PCM16 mono chunk into the documented JSON envelope."""
    return json.dumps(
        {
            "data": base64.b64encode(pcm16_bytes).decode("ascii"),
            "mimeType": f"audio/pcm;rate={sample_rate}",
        }
    )


def _decode_inline_data(part: dict) -> bytes:
    inline = part.get("inlineData") or part.get("inline_data") or {}
    if not isinstance(inline, dict):
        return b""
    encoded = inline.get("data") or ""
    if not encoded:
        return b""
    try:
        return base64.b64decode(encoded)
    except (ValueError, TypeError):
        logger.warning("addis_realtime_invalid_audio_base64")
        return b""


def decode_realtime_event(message: object) -> RealtimeEvent:
    """Decode a raw WebSocket frame into a :class:`RealtimeEvent`."""
    if isinstance(message, (bytes, bytearray)):
        try:
            message = message.decode("utf-8")
        except UnicodeDecodeError:
            return RealtimeEvent(error="Realtime message was not valid UTF-8 JSON")
    if isinstance(message, str):
        try:
            payload = json.loads(message)
        except json.JSONDecodeError:
            return RealtimeEvent(error="Realtime message was not valid JSON")
    elif isinstance(message, dict):
        payload = message
    else:
        return RealtimeEvent(error="Unsupported realtime message type")

    if not isinstance(payload, dict):
        return RealtimeEvent(error="Realtime payload was not an object")

    event = RealtimeEvent(raw=payload)

    if payload.get("setupComplete") is True:
        event.setup_complete = True
    if payload.get("type") == "status":
        message_text = str(payload.get("message") or "")
        if "ready to start" in message_text.lower():
            event.setup_complete = True

    error = payload.get("error")
    if error:
        if isinstance(error, dict):
            event.error = str(error.get("message") or error.get("status") or error)
        else:
            event.error = str(error)

    usage = payload.get("usageMetadata")
    if isinstance(usage, dict):
        event.usage = usage

    server_content = payload.get("serverContent")
    if isinstance(server_content, dict):
        if server_content.get("turnComplete") is True:
            event.turn_complete = True
        model_turn = server_content.get("modelTurn") or {}
        parts = model_turn.get("parts") if isinstance(model_turn, dict) else None
        audio_parts: list[bytes] = []
        text_parts: list[str] = []
        if isinstance(parts, list):
            for part in parts:
                if not isinstance(part, dict):
                    continue
                audio = _decode_inline_data(part)
                if audio:
                    audio_parts.append(audio)
                if isinstance(part.get("text"), str):
                    text_parts.append(part["text"])
        if audio_parts:
            event.audio = b"".join(audio_parts)
        if text_parts:
            event.text = "".join(text_parts)

    return event


class AddisRealtimeSession:
    """Async WebSocket session for Addis realtime audio."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        url: Optional[str] = None,
        model: Optional[str] = None,
        input_sample_rate: int = 16000,
        output_sample_rate: int = 24000,
    ):
        self._api_key = api_key
        self._url = url
        self.model = model or getattr(settings, "addis_ai_realtime_model", "አሌፍ-1.2-realtime-audio")
        self.input_sample_rate = input_sample_rate
        self.output_sample_rate = output_sample_rate
        self._ws: Any = None

    @property
    def is_connected(self) -> bool:
        return self._ws is not None

    async def connect(self):
        if websockets is None:
            raise RuntimeError("websockets package is required for Addis realtime audio")
        try:
            self._ws = await websockets.connect(build_realtime_url(self._api_key, self._url))
        except Exception as exc:
            # Connection exceptions can include the full URL (with apiKey).
            logger.warning(
                "addis_realtime_connect_failed", error_type=type(exc).__name__
            )
            raise RuntimeError("Addis realtime connection unavailable") from None
        return self

    async def wait_ready(self, timeout: float = 10.0) -> RealtimeEvent:
        """Wait for the documented setupComplete/ready handshake."""
        if not self._ws:
            raise RuntimeError("Realtime session is not connected")

        async def _wait() -> RealtimeEvent:
            while True:
                raw = await self._ws.recv()
                event = decode_realtime_event(raw)
                if event.error:
                    logger.warning("addis_realtime_upstream_error")
                    raise RuntimeError("Addis realtime error")
                if event.setup_complete:
                    return event

        return await asyncio.wait_for(_wait(), timeout=timeout)

    async def send_audio(self, pcm16_bytes: bytes) -> None:
        if not self._ws:
            raise RuntimeError("Realtime session is not connected")
        await self._ws.send(encode_audio_chunk(pcm16_bytes, sample_rate=self.input_sample_rate))

    async def recv_event(self) -> RealtimeEvent:
        if not self._ws:
            raise RuntimeError("Realtime session is not connected")
        event = decode_realtime_event(await self._ws.recv())
        if event.error:
            logger.warning("addis_realtime_upstream_error")
            raise RuntimeError("Addis realtime error")
        return event

    async def receive_audio(self, max_events: int = 200) -> AsyncGenerator[RealtimeEvent, None]:
        """Yield events for one model turn until turnComplete."""
        for _ in range(max_events):
            event = await self.recv_event()
            yield event
            if event.turn_complete:
                return

    async def close(self) -> None:
        ws, self._ws = self._ws, None
        if ws is not None:
            await ws.close()

    async def __aenter__(self):
        return await self.connect()

    async def __aexit__(self, *exc_info):
        await self.close()
        return False
