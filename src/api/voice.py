"""Voice API endpoints: TTS synthesis and STT transcription."""

from typing import Optional

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from src.api.auth import get_current_user
from src.config import settings
from src.database.models import User
from src.voice.audio import guess_mime_from_bytes
from src.voice.catalog import (
    VOICE_CATALOG,
    default_voice_for_language,
    is_valid_voice,
)
from src.voice.providers import speech_registry as _speech_registry
from src.voice.providers.types import normalize_language_code

logger = structlog.get_logger()
router = APIRouter(prefix="/voice", tags=["Voice"])

_MEDIA_TYPES = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "pcm": "audio/pcm",
}


class VoiceSynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1)
    language: str = "am"
    voice: Optional[str] = None


@router.get("/voices")
async def list_voices(language: Optional[str] = Query(None)):
    """List the 28 Addis Voices 2 voices, optionally filtered by language."""
    code = normalize_language_code(language) if language else None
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
    text = request.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text is empty")

    language = normalize_language_code(request.language)
    if language not in ("am", "om", "en"):
        raise HTTPException(
            status_code=400,
            detail="Unsupported language; use am, om, or en",
        )

    if request.voice is not None and not is_valid_voice(request.voice):
        raise HTTPException(status_code=400, detail="Unknown voice_id")

    try:
        result = await _speech_registry.synthesize(text, language=language, voice=request.voice)
    except NotImplementedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("voice_synthesize_failed", error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc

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
    preferred_provider: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
):
    """Transcribe an uploaded audio clip via the speech provider chain."""
    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audio is empty")
    if len(audio_bytes) > settings.telegram_voice_max_size:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Audio too large: {len(audio_bytes)} bytes "
                f"(max {settings.telegram_voice_max_size})"
            ),
        )

    mime_type = audio.content_type or guess_mime_from_bytes(audio_bytes) or "audio/webm"
    lang = normalize_language_code(language) if language else None
    if language and lang not in ("am", "om", "en"):
        lang = language.strip().lower()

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
        logger.error("voice_transcribe_failed", error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "text": result.text,
        "transcript": result.text,
        "language": result.language,
        "language_confidence": result.language_confidence,
        "duration_seconds": result.duration_seconds,
    }
