"""Topic label normalization shared by ingestion and retrieval.

Curriculum headings arrive as ``"3.1 Carbohydrates"``, ``"Topic 2: Cell
Structure"`` or ``"Unit 3: Biochemical Molecules"`` while callers filter with
conceptual labels. Both sides go through :func:`normalize_topic` so the exact
match used by the vector store is at least comparing the same shape.
"""

import re

# Keep in sync with ``_TOPIC_PREFIX_RE`` in ``src/ingestion/textbook.py``: the
# prefix accepted by ``extract_topic`` must be exactly the prefix stripped here,
# otherwise a heading like ``"Topic 2 Cell Structure"`` is extracted raw but not
# normalized, and exact-match topic filters miss it.
_PREFIX_RE = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*\.?\s+|(?:topic|lesson|unit|chapter|section)\s+\d+(?:[:.\-]|\s)+)",
    re.IGNORECASE,
)


def normalize_topic(topic: str | None) -> str:
    """Canonicalize a topic label for storage and exact-match filtering.

    Strips section numbering and ``Topic/Unit/Lesson N:`` prefixes, collapses
    whitespace, trims punctuation and case-folds.
    """
    if not topic:
        return ""
    text = _PREFIX_RE.sub("", str(topic).strip())
    text = re.sub(r"\s+", " ", text).strip(" .:-")
    return text.casefold()


def normalize_metadata_topic(metadata: dict | None) -> dict:
    """Return a copy of ``metadata`` with its ``topic`` canonicalized.

    Legacy ingestion stored raw heading labels (``"3.1 Carbohydrates"``,
    ``"Biochemical Molecules"``) while retrieval filters on normalized labels
    (``"carbohydrates"``), so the two never matched. Ingestion and the backfill
    script both funnel metadata through this helper to keep stored values in
    the same shape as query values. Missing or empty topics are left untouched
    and the input mapping is never mutated.
    """
    normalized = dict(metadata or {})
    topic = normalized.get("topic")
    if topic:
        normalized["topic"] = normalize_topic(topic)
    return normalized
