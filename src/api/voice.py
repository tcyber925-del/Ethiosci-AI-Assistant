"""Voice API endpoints: TTS synthesis, STT transcription, and realtime audio."""

import asyncio
import base64
import binascii
import json
from typing import Optional

import structlog
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import Response
from pydantic import BaseModel, Field

from src.api.auth import get_current_user, resolve_user_from_token
from src.config import get_addis_api_key, settings
from src.core.errors import AuthError
from src.database.models import User
from src.database.session import async_session_factory
from src.voice.audio import guess_mime_from_bytes
from src.voice.catalog import (
    VOICE_CATALOG,
    default_voice_for_language,
    voice_language,
)
from src.voice.providers import AddisProvider
from src.voice.providers import speech_registry as _speech_registry
from src.voice.validation import (
    validate_language,
    validate_language_and_voice,
    validate_tts_text,
)

logger = structlog.get_logger()
router = APIRouter(prefix="/voice", tags=["Voice"])

_REALTIME_READY_TIMEOUT = 10.0

_MEDIA_TYPES = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "pcm": "audio/pcm",
}


class VoiceSynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1)
    language: Optional[str] = None
    voice: Optional[str] = None


@router.get("/voices")
async def list_voices(language: Optional[str] = Query(None)):
    """List the 28 Addis Voices 2 voices, optionally filtered by language."""
    try:
        code = validate_language(language)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    voices = [
        {
            "id": voice.id,
            "name": voice.name,
            "language": voice.language,
            "language_label": voice.language_label,
            "gender": voice.gender,
            "style": voice.style,
            "descriptor": voice.descriptor,
            "label": voice.label(),
            "default": voice.id == default_voice_for_language(voice.language),
        }
        for voice in VOICE_CATALOG
        if not code or voice.language == code
    ]
    return {"voices": voices, "count": len(voices)}


@router.post("/synthesize")
async def voice_synthesize(
    request: VoiceSynthesizeRequest,
    current_user: User = Depends(get_current_user),
):
    """Synthesize speech from text via the speech provider fallback chain."""
    try:
        text = validate_tts_text(request.text)
        language, voice = validate_language_and_voice(request.language, request.voice)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        result = await _speech_registry.synthesize(text, language=language, voice=voice)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotImplementedError as exc:
        raise HTTPException(status_code=422, detail="Unsupported synthesis language") from exc
    except Exception as exc:
        logger.error("voice_synthesize_failed", error_type=type(exc).__name__)
        raise HTTPException(status_code=500, detail="Voice synthesis failed") from exc

    fmt = (result.format or "mp3").lower()
    media_type = _MEDIA_TYPES.get(fmt, f"audio/{fmt}")
    return Response(
        content=result.audio_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": "inline",
            "Cache-Control": "public, max-age=3600",
            "X-Audio-Duration": str(result.duration_seconds),
        },
    )


@router.post("/transcribe")
async def voice_transcribe(
    audio: UploadFile = File(...),
    language: Optional[str] = Form(None),
    voice: Optional[str] = Form(None),
    preferred_provider: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
):
    """Transcribe an uploaded audio clip via the speech provider chain."""
    try:
        lang, validated_voice = validate_language_and_voice(language, voice)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if lang is None and validated_voice:
        lang = voice_language(validated_voice)

    max_bytes = settings.voice_api_max_upload_bytes
    if audio.size is not None and audio.size > max_bytes:
        raise HTTPException(status_code=400, detail="Audio too large")
    # Bound the read so oversized uploads are never fully buffered in memory.
    audio_bytes = await audio.read(max_bytes + 1)
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audio is empty")
    if len(audio_bytes) > max_bytes:
        raise HTTPException(status_code=400, detail="Audio too large")

    mime_type = audio.content_type or guess_mime_from_bytes(audio_bytes) or "audio/webm"

    try:
        result = await _speech_registry.transcribe(
            audio_bytes,
            language=lang,
            mime_type=mime_type,
            preferred_provider=preferred_provider,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("voice_transcribe_failed", error_type=type(exc).__name__)
        raise HTTPException(status_code=500, detail="Voice transcription failed") from exc

    return {
        "text": result.text,
        "transcript": result.text,
        "language": result.language,
        "language_confidence": result.language_confidence,
        "duration_seconds": result.duration_seconds,
    }


# ── Realtime audio WebSocket bridge ─────────────────────────────────────


def _extract_websocket_token(websocket: WebSocket) -> Optional[str]:
    auth_header = websocket.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    token = websocket.query_params.get("token") or websocket.query_params.get("access_token")
    return token or None


async def _authenticate_websocket(websocket: WebSocket) -> User:
    token = _extract_websocket_token(websocket)
    if not token:
        raise AuthError("missing_token", "Authentication required")
    async with async_session_factory()() as session:
        return await resolve_user_from_token(token, session)


def _create_realtime_session():
    if not get_addis_api_key():
        raise RuntimeError("ADDIS_API_KEY not configured")
    return AddisProvider().create_realtime_session()


def _decode_realtime_client_frame(text: str) -> Optional[bytes]:
    """Decode a client JSON frame; return None for a control ping."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Realtime frame was not valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("Realtime frame must be a JSON object")
    frame_type = payload.get("type")
    if frame_type == "ping":
        return None
    if frame_type not in (None, "audio"):
        raise ValueError(f"Unsupported realtime frame type: {frame_type}")
    encoded = payload.get("data") or payload.get("audio")
    if not isinstance(encoded, str) or not encoded:
        raise ValueError("Audio frame must include base64 'data'")
    try:
        return base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Audio frame contains invalid base64 data") from exc


def _serialize_realtime_event(event) -> dict:
    return {
        "type": "response",
        "audio_b64": base64.b64encode(event.audio).decode("ascii") if event.audio else None,
        "text": event.text,
        "turn_complete": event.turn_complete,
        "usage": event.usage or {},
    }


async def _safe_ws_send_json(websocket: WebSocket, payload: dict) -> bool:
    try:
        await websocket.send_json(payload)
        return True
    except Exception:
        return False


async def _safe_ws_close(websocket: WebSocket, code: int = 1000, reason: str = "") -> None:
    try:
        await websocket.close(code=code, reason=reason)
    except Exception:
        pass


async def _close_realtime_session(session) -> None:
    if session is None:
        return
    try:
        await session.close()
    except Exception as exc:
        logger.warning("voice_realtime_close_failed", error_type=type(exc).__name__)


async def _bridge_client_to_realtime(websocket: WebSocket, session) -> None:
    """Forward client PCM16 frames (binary or JSON base64) to Addis."""
    while True:
        message = await websocket.receive()
        if message.get("type") == "websocket.disconnect":
            return
        audio_bytes = message.get("bytes")
        if audio_bytes is not None:
            if not audio_bytes:
                raise ValueError("Received empty audio frame")
            await session.send_audio(audio_bytes)
            continue
        text = message.get("text")
        if text is not None:
            chunk = _decode_realtime_client_frame(text)
            if chunk is None:
                await websocket.send_json({"type": "pong"})
                continue
            if not chunk:
                raise ValueError("Received empty audio frame")
            await session.send_audio(chunk)


async def _bridge_realtime_to_client(websocket: WebSocket, session) -> None:
    """Relay decoded Addis realtime events to the client WebSocket."""
    while True:
        event = await session.recv_event()
        await websocket.send_json(_serialize_realtime_event(event))


@router.websocket("/realtime")
async def voice_realtime(websocket: WebSocket):
    """Authenticated WebSocket bridge to the Addis realtime audio relay.

    Client → server frames: binary PCM16 mono 16 kHz, or JSON
    ``{"type": "audio", "data": "<base64 PCM16>"}`` (``{"type": "ping"}``
    is answered with ``{"type": "pong"}``).
    Server → client frames: ``{"type": "ready", "model": ...}``,
    ``{"type": "response", "audio_b64": ..., "text": ..., ...}`` and
    ``{"type": "error", "error": ...}``.
    """
    await websocket.accept()
    try:
        await _authenticate_websocket(websocket)
    except AuthError as exc:
        await _safe_ws_send_json(
            websocket, {"type": "error", "code": exc.code, "error": exc.detail}
        )
        await _safe_ws_close(websocket, code=4401, reason=exc.code[:120])
        return
    except Exception as exc:
        logger.warning("voice_realtime_auth_failed", error_type=type(exc).__name__)
        await _safe_ws_send_json(websocket, {"type": "error", "error": "Authentication failed"})
        await _safe_ws_close(websocket, code=4401, reason="authentication failed")
        return

    session = None
    try:
        session = _create_realtime_session()
        await session.connect()
        await session.wait_ready(timeout=_REALTIME_READY_TIMEOUT)
        await websocket.send_json({"type": "ready", "model": getattr(session, "model", None)})
    except Exception as exc:
        logger.warning("voice_realtime_connect_failed", error_type=type(exc).__name__)
        await _safe_ws_send_json(
            websocket, {"type": "error", "error": "Realtime service unavailable"}
        )
        await _safe_ws_close(websocket, code=1011, reason="realtime unavailable")
        await _close_realtime_session(session)
        return

    client_task = asyncio.create_task(_bridge_client_to_realtime(websocket, session))
    provider_task = asyncio.create_task(_bridge_realtime_to_client(websocket, session))
    try:
        done, pending = await asyncio.wait(
            {client_task, provider_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if task.cancelled():
                continue
            exc = task.exception()
            if exc is None or isinstance(exc, WebSocketDisconnect):
                continue
            logger.warning("voice_realtime_bridge_error", error_type=type(exc).__name__)
            await _safe_ws_send_json(
                websocket, {"type": "error", "error": "Realtime service error"}
            )
            await _safe_ws_close(websocket, code=1011, reason="realtime error")
    finally:
        for task in (client_task, provider_task):
            if not task.done():
                task.cancel()
        await asyncio.gather(client_task, provider_task, return_exceptions=True)
        await _close_realtime_session(session)
        await _safe_ws_close(websocket, code=1000)
