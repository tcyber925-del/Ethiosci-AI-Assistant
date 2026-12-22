"""Read the curriculum corpus snapshot from the Chroma SQLite file.

The retrieval gate must run in CI without an embedding provider, a running
Postgres/Chroma server, or the ``chromadb`` package. The repository already
ships the ingested curriculum store at ``data/vectors_new/chroma.sqlite3``, so
we read the documents and metadata straight from its SQLite schema.

Only the ``METADATA`` segment of the requested collection is read: Chroma keeps
the authoritative document/metadata rows there, while other segments can hold
stale copies from earlier index rebuilds.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_VECTOR_DB = Path(__file__).resolve().parents[2] / "data" / "vectors_new" / "chroma.sqlite3"
DEFAULT_COLLECTION = "ethiobio_curriculum"

_CORPUS_QUERY = """
    SELECT e.embedding_id, m.key, m.string_value, m.int_value
    FROM embeddings e
    JOIN segments s ON s.id = e.segment_id
    JOIN collections c ON c.id = s.collection
    JOIN embedding_metadata m ON m.id = e.id
    WHERE c.name = ? AND s.scope = 'METADATA'
    ORDER BY e.id
"""


class RetrievalGateError(RuntimeError):
    """Raised when the retrieval gate cannot run or its fixtures are invalid."""


@dataclass(frozen=True)
class CorpusChunk:
    """One curriculum chunk: the vector-store id plus its text and metadata."""

    id: str
    document: str
    metadata: dict[str, Any] = field(default_factory=dict)


def load_chroma_corpus(
    db_path: str | Path = DEFAULT_VECTOR_DB,
    collection: str = DEFAULT_COLLECTION,
) -> list[CorpusChunk]:
    """Load every chunk of ``collection`` from a Chroma SQLite database.

    Raises:
        FileNotFoundError: the database file does not exist.
        RetrievalGateError: the collection has no documents.
    """
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"Chroma database not found: {path}")

    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = connection.execute(_CORPUS_QUERY, (collection,)).fetchall()
    finally:
        connection.close()

    grouped: dict[str, dict[str, Any]] = {}
    for embedding_id, key, string_value, int_value in rows:
        entry = grouped.setdefault(embedding_id, {"document": "", "metadata": {}})
        if key == "chroma:document":
            entry["document"] = string_value or ""
        else:
            entry["metadata"][key] = string_value if string_value is not None else int_value

    chunks = [
        CorpusChunk(id=embedding_id, document=entry["document"], metadata=entry["metadata"])
        for embedding_id, entry in grouped.items()
        if entry["document"]
    ]
    if not chunks:
        raise RetrievalGateError(f"No documents found for collection {collection!r} in {path}")
    return chunks
