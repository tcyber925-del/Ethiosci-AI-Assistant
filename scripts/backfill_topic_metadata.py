"""Normalize ``topic`` metadata on existing knowledge_embeddings rows.

Legacy ingestion stored raw heading labels (``"3.1 Carbohydrates"``,
``"Biochemical Molecules"``) while retrieval now filters on normalized labels
(``"carbohydrates"``), so topic-filtered queries matched nothing on the old
corpus. Re-ingesting fixes it going forward; this script migrates the rows
already in the database without re-embedding anything.

The table is read in keyed batches selecting only ``id`` and ``metadata``, so
the ``content`` column and the embedding vectors are never materialized in
memory. Each batch is committed as it is processed, so a late failure keeps
earlier progress.

Operational note: dense (pgvector) topic filters compare ``metadata->>'topic'``
exactly against the normalized query, so raw rows keep missing topic-filtered
dense search until this script has run. BM25 normalizes both sides and the
retriever falls back without the topic predicate, but the vector store adapter
has no such fallback. Run the backfill (or re-ingest) before relying on topic
filters.

Usage:
    python scripts/backfill_topic_metadata.py            # apply
    python scripts/backfill_topic_metadata.py --dry-run  # report only
"""

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import select, update  # noqa: E402

from src.database.models import KnowledgeEmbedding  # noqa: E402
from src.database.session import async_session_factory  # noqa: E402
from src.rag.topic import normalize_metadata_topic  # noqa: E402


async def backfill_topics(dry_run: bool = False, batch_size: int = 500) -> int:
    """Rewrite raw topic labels to their canonical form. Returns rows changed."""
    factory = async_session_factory()
    updated = 0
    last_id = None
    async with factory() as session:
        while True:
            stmt = (
                select(KnowledgeEmbedding.id, KnowledgeEmbedding.embedding_metadata)
                .order_by(KnowledgeEmbedding.id)
                .limit(batch_size)
            )
            if last_id is not None:
                stmt = stmt.where(KnowledgeEmbedding.id > last_id)
            rows = (await session.execute(stmt)).all()
            if not rows:
                break
            last_id = rows[-1].id
            changed = []
            for row in rows:
                metadata = row.embedding_metadata or {}
                normalized = normalize_metadata_topic(metadata)
                if normalized == metadata:
                    continue
                updated += 1
                if not dry_run:
                    changed.append({"id": row.id, "embedding_metadata": normalized})
            if changed:
                # ORM bulk update by primary key, one statement per batch.
                await session.execute(update(KnowledgeEmbedding), changed)
                await session.commit()
    return updated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report how many rows would change without writing",
    )
    args = parser.parse_args()
    updated = asyncio.run(backfill_topics(dry_run=args.dry_run))
    verb = "would update" if args.dry_run else "updated"
    print(f"{verb} {updated} knowledge_embeddings row(s)")


if __name__ == "__main__":
    main()
