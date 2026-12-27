"""Shared validation for voice API inputs (language / voice / TTS length)."""

from typing import Optional

from src.config import settings
from src.voice.catalog import is_valid_voice, voice_language
from src.voice.providers.types import normalize_language_code

SUPPORTED_SPEECH_LANGUAGES = ("am", "om", "en")
SUPPORTED_STT_LANGUAGES = ("am", "om", "en")


def validate_language(language: Optional[str]) -> Optional[str]:
    """Normalize and validate a speech language code, rejecting unsupported values."""
    if language is None:
        return None
    code = normalize_language_code(language)
    if code not in SUPPORTED_SPEECH_LANGUAGES:
        raise ValueError("Unsupported language; use am, om, or en")
    return code


def validate_voice(voice: Optional[str]) -> Optional[str]:
    """Validate a voice id against the built-in catalog."""
    if voice is None:
        return None
    if not is_valid_voice(voice):
        raise ValueError("Unknown voice_id")
    return voice


def validate_language_and_voice(
    language: Optional[str],
    voice: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    """Validate both inputs and reject conflicting language/voice pairs."""
    lang = validate_language(language)
    validated_voice = validate_voice(voice)
    if lang and validated_voice:
        voice_lang = voice_language(validated_voice)
        if voice_lang and voice_lang != lang:
            raise ValueError("Selected voice does not match language")
    return lang, validated_voice


def validate_tts_text(text: str) -> str:
    """Strip and bound paid TTS input length."""
    stripped = text.strip()
    if not stripped:
        raise ValueError("Text is empty")
    if len(stripped) > settings.voice_tts_max_chars:
        raise ValueError(f"Text too long (max {settings.voice_tts_max_chars} characters)")
    return stripped
