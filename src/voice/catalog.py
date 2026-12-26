"""Catalog of Addis Voices 2 voices (Amharic + Afaan Oromo).

The catalog mirrors the live catalog observed at docs verification time:
19 Amharic voices and 9 Afaan Oromo voices (28 total). Voice IDs are the
values passed to ``POST /api/v1/voice/generations`` as ``voice_id``.

Availability can change without a docs release, so callers should treat this
as the built-in default catalog and tolerate unknown IDs supplied by users
only where the upstream API is the source of truth.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class VoiceInfo:
    id: str
    name: str
    language: str
    gender: str
    style: str
    descriptor: str

    @property
    def language_label(self) -> str:
        return LANGUAGE_LABELS.get(self.language, self.language)

    def label(self) -> str:
        return f"{self.name} ({self.language_label} · {self.gender} · {self.style})"


LANGUAGE_LABELS: dict[str, str] = {
    "am": "Amharic",
    "om": "Afaan Oromo",
    "en": "English",
}

DEFAULT_VOICE_BY_LANGUAGE: dict[str, str] = {
    "am": "am-hamen",
    "om": "om-bikila",
}

VOICE_CATALOG: tuple[VoiceInfo, ...] = (
    # ── Amharic (19) ─────────────────────────────────────────────────────
    VoiceInfo(
        id="am-hamen",
        name="Hamen",
        language="am",
        gender="female",
        style="Conversational",
        descriptor="Warm conversational delivery",
    ),
    VoiceInfo(
        id="am-yohanes-calm",
        name="Yohannes",
        language="am",
        gender="male",
        style="Narration",
        descriptor="Low-key reflective tone",
    ),
    VoiceInfo(
        id="am-tesfa",
        name="Tesfa",
        language="am",
        gender="male",
        style="Commercial",
        descriptor="Confident forward-leaning read",
    ),
    VoiceInfo(
        id="am-muaz",
        name="Muaz",
        language="am",
        gender="male",
        style="Commercial",
        descriptor="Clear expressive delivery",
    ),
    VoiceInfo(
        id="am-roba",
        name="Roba",
        language="am",
        gender="male",
        style="Commercial",
        descriptor="Energetic bright tone",
    ),
    VoiceInfo(
        id="am-nejat",
        name="Nejat",
        language="am",
        gender="female",
        style="Conversational",
        descriptor="Smooth measured elegance",
    ),
    VoiceInfo(
        id="am-loza",
        name="Loza",
        language="am",
        gender="female",
        style="Narration",
        descriptor="Smooth polished narration",
    ),
    VoiceInfo(
        id="am-nahom",
        name="Nahom",
        language="am",
        gender="male",
        style="Narration",
        descriptor="Deep calm resonance",
    ),
    VoiceInfo(
        id="am-simon",
        name="Simon",
        language="am",
        gender="male",
        style="Commercial",
        descriptor="Calm storytelling voice",
    ),
    VoiceInfo(
        id="am-amanuel",
        name="Amanuel",
        language="am",
        gender="male",
        style="Narration",
        descriptor="Calm soothing magnetic narrative",
    ),
    VoiceInfo(
        id="am-tewodros",
        name="Tewodros",
        language="am",
        gender="male",
        style="Commercial",
        descriptor="Energetic commercial promotional delivery",
    ),
    VoiceInfo(
        id="am-kaleb",
        name="Kaleb",
        language="am",
        gender="male",
        style="Narration",
        descriptor="Immersive suspenseful storytelling",
    ),
    VoiceInfo(
        id="am-dawit",
        name="Dawit",
        language="am",
        gender="male",
        style="Narration",
        descriptor="Reflective soothing historical narration",
    ),
    VoiceInfo(
        id="am-meron",
        name="Meron",
        language="am",
        gender="female",
        style="Narration",
        descriptor="Dramatic suspenseful storytelling",
    ),
    VoiceInfo(
        id="am-makda",
        name="Makda",
        language="am",
        gender="female",
        style="News",
        descriptor="Professional informative journalistic delivery",
    ),
    VoiceInfo(
        id="am-feven",
        name="Feven",
        language="am",
        gender="female",
        style="Conversational",
        descriptor="Empathetic motivational conversational delivery",
    ),
    VoiceInfo(
        id="am-melat",
        name="Melat",
        language="am",
        gender="female",
        style="Conversational",
        descriptor="Authentic relatable conversational delivery",
    ),
    VoiceInfo(
        id="am-dibora",
        name="Dibora",
        language="am",
        gender="female",
        style="Educational",
        descriptor="Educational coaching empowering delivery",
    ),
    VoiceInfo(
        id="am-sara",
        name="Sara",
        language="am",
        gender="female",
        style="Narration",
        descriptor="Motherly warm inspiring delivery",
    ),
    # ── Afaan Oromo (9) ──────────────────────────────────────────────────
    VoiceInfo(
        id="om-bikila",
        name="Bikila",
        language="om",
        gender="male",
        style="News",
        descriptor="Serious informative journalist",
    ),
    VoiceInfo(
        id="om-ayyaantuu",
        name="Ayyaantuu",
        language="om",
        gender="female",
        style="News",
        descriptor="Serious informative news anchor",
    ),
    VoiceInfo(
        id="om-leensaa",
        name="Leensaa",
        language="om",
        gender="female",
        style="Conversational",
        descriptor="Conversational welcoming podcast host",
    ),
    VoiceInfo(
        id="om-hawi",
        name="Hawi",
        language="om",
        gender="female",
        style="Educational",
        descriptor="Educational informative engaging delivery",
    ),
    VoiceInfo(
        id="om-diriba",
        name="Diriba",
        language="om",
        gender="male",
        style="Narration",
        descriptor="Deep calm resonance",
    ),
    VoiceInfo(
        id="om-obse",
        name="Obse",
        language="om",
        gender="female",
        style="Narration",
        descriptor="Smooth polished narration",
    ),
    VoiceInfo(
        id="om-leta",
        name="Leta",
        language="om",
        gender="male",
        style="Narration",
        descriptor="Low-key reflective tone",
    ),
    VoiceInfo(
        id="om-ebba",
        name="Ebba",
        language="om",
        gender="male",
        style="Commercial",
        descriptor="Energetic commercial promotional delivery",
    ),
    VoiceInfo(
        id="om-chala",
        name="Chala",
        language="om",
        gender="male",
        style="Commercial",
        descriptor="Calm storytelling promotional voice",
    ),
)

VOICES_BY_ID: dict[str, VoiceInfo] = {voice.id: voice for voice in VOICE_CATALOG}


def get_voice(voice_id: str | None) -> VoiceInfo | None:
    if not voice_id:
        return None
    return VOICES_BY_ID.get(voice_id)


def is_valid_voice(voice_id: str | None) -> bool:
    return bool(voice_id and voice_id in VOICES_BY_ID)


def voices_for_language(language: str | None) -> list[VoiceInfo]:
    code = (language or "").strip().lower().split("-")[0].split("_")[0]
    if not code:
        return list(VOICE_CATALOG)
    return [voice for voice in VOICE_CATALOG if voice.language == code]


def default_voice_for_language(language: str | None) -> str:
    code = (language or "").strip().lower().split("-")[0].split("_")[0]
    return DEFAULT_VOICE_BY_LANGUAGE.get(code, DEFAULT_VOICE_BY_LANGUAGE["am"])


def voice_language(voice_id: str | None) -> str | None:
    voice = get_voice(voice_id)
    return voice.language if voice else None
