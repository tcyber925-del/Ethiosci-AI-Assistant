"""Language detection/marker helpers for cross-provider LLM routing.

Addis AI is the Amharic/Afaan Oromo fallback provider; its ``chat_generate``
API takes an explicit ``target_language``. The generic provider interface only
receives OpenAI-style messages, so the manager passes the resolved request
language to the provider as a system marker and skips Addis entirely for
unsupported languages (English/bilingual).
"""

import re
from typing import Optional

LANGUAGE_MARKER_PREFIX = "__language__:"
SUPPORTED_ADDIS_LANGUAGES = ("am", "om")

# Output-language directives emitted by tutor/agent prompts.
_DIRECTIVE_PATTERNS = (
    re.compile(
        r"(?:respond entirely in|generate all content in|generate content in|"
        r"write the summary in|answer in|respond in|translate .*? to)\s+([^\n.]+)",
        re.IGNORECASE,
    ),
)


def language_marker(code: str) -> dict:
    return {"role": "system", "content": f"{LANGUAGE_MARKER_PREFIX}{code}"}


def extract_language_marker(messages: list[dict]) -> Optional[str]:
    for msg in messages:
        if msg.get("role") != "system":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.startswith(LANGUAGE_MARKER_PREFIX):
            code = content.split(":", 1)[1].strip().lower()
            if code:
                return code
    return None


def _message_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    return ""


def _classify_directive_text(text: str) -> Optional[str]:
    lowered = text.lower()
    if not lowered:
        return None
    # Bilingual prompts often contain both words; classify them first.
    if (
        "both english and amharic" in lowered
        or "english with amharic" in lowered
        or "english/amharic" in lowered
        or "in both languages" in lowered
        or "bilingual" in lowered
    ):
        return "both"
    if "afaan oromo" in lowered or "afaan oromoo" in lowered:
        return "om"
    if "amharic" in lowered or "አማርኛ" in lowered:
        return "am"
    if "english" in lowered:
        return "en"
    return None


def _infer_from_messages(messages: list[dict]) -> Optional[str]:
    # Prefer explicit directives (user messages first so a system prompt that
    # merely lists supported languages does not mask the request).
    ordered = [m for m in messages if m.get("role") == "user"] + [
        m for m in messages if m.get("role") != "user"
    ]
    for msg in ordered:
        text = _message_text(msg.get("content"))
        for pattern in _DIRECTIVE_PATTERNS:
            for match in pattern.finditer(text):
                code = _classify_directive_text(match.group(1))
                if code:
                    return code
    # Fallback: look for an explicit language mention in user content.
    for msg in ordered:
        text = _message_text(msg.get("content"))
        if msg.get("role") == "user":
            code = _classify_directive_text(text)
            if code:
                return code
    return None


def infer_request_language(messages: list[dict]) -> Optional[str]:
    """Infer the requested response language from OpenAI-style messages."""
    marker = extract_language_marker(messages)
    if marker:
        return marker
    return _infer_from_messages(messages)


def with_language_marker(messages: list[dict], code: str) -> list[dict]:
    """Return a copy of messages with a language marker for the provider."""
    if extract_language_marker(messages):
        return list(messages)
    return [language_marker(code), *messages]
