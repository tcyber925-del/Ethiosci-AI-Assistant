"""Topic label normalization shared by ingestion and retrieval.

Curriculum headings arrive as ``"3.1 Carbohydrates"``, ``"Topic 2: Cell
Structure"`` or ``"Unit 3: Biochemical Molecules"`` while callers filter with
conceptual labels. Both sides go through :func:`normalize_topic` so the exact
match used by the vector store is at least comparing the same shape.
"""

import re

_PREFIX_RE = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*\.?\s+|(?:topic|lesson|unit|chapter|section)\s+\d+\s*[:.\-]\s*)",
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
