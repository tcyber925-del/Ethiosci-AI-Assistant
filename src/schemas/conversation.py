from dataclasses import dataclass, field
from typing import Literal, Optional

# Socratic-first is the product default for ordinary learner tutoring. This
# constant and resolve_socratic_mode() are the single source of truth for the
# default: an omitted mode flag means guided tutoring, while an explicit False
# keeps direct explanation available. Revealing the answer always selects
# direct mode.
SOCRATIC_FIRST_DEFAULT = True

_TRUTHY_STRINGS = {"1", "true", "yes", "on"}
_FALSY_STRINGS = {"0", "false", "no", "off"}


def _coerce_optional_bool(value: object) -> Optional[bool]:
    """Parse a bool-ish value, returning None when it expresses no preference."""
    if value is None:
        return None
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in _TRUTHY_STRINGS:
            return True
        if normalized in _FALSY_STRINGS:
            return False
        return None
    return bool(value)


def resolve_socratic_mode(value: object = None, *, reveal_answer: object = None) -> bool:
    """Resolve the effective Socratic mode from an optional client override.

    ``None`` (or an empty/unknown value) means the client did not express a
    preference, so the Socratic-first product default applies. An explicit
    boolean is honored. ``reveal_answer`` always wins: asking for the answer is
    an explicit direct-explanation request.
    """
    if _coerce_optional_bool(reveal_answer) is True:
        return False
    resolved = _coerce_optional_bool(value)
    return SOCRATIC_FIRST_DEFAULT if resolved is None else resolved


@dataclass(frozen=True)
class ConversationRequest:
    user_id: str
    conversation_id: str
    session_id: str
    transcript: str
    language: Optional[str] = None
    language_confidence: Optional[float] = None
    modality: Literal["text", "voice"] = "text"
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ConversationResponse:
    answer: str
    language: str = "en"
    sources: list = field(default_factory=list)
    model_used: str = ""
    confidence: float = 0.0
    status: str = "approved"
    requires_teacher_review: bool = False
    session_id: str = ""
    metadata: dict = field(default_factory=dict)
