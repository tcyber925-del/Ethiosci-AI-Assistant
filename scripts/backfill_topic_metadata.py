"""Normalize ``topic`` metadata on existing knowledge_embeddings rows.

Legacy ingestion stored raw heading labels (``"3.1 Carbohydrates"``,
``"Biochemical Molecules"``) while retrieval now filters on normalized labels
(``"carbohydrates"``), so topic-filtered queries matched nothing on the old
corpus. Re-ingesting fixes it going forward; this script migrates the rows
already in the database without re-embedding anything.

Usage:
    python scripts/backfill_topic_metadata.py            # apply
    python scripts/backfill_topic_metadata.py --dry-run  # report only
"""

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import select  # noqa: E402

from src.database.models import KnowledgeEmbedding  # noqa: E402
from src.database.session import async_session_factory  # noqa: E402
from src.rag.topic import normalize_metadata_topic  # noqa: E402


async def backfill_topics(dry_run: bool = False, batch_size: int = 500) -> int:
    """Rewrite raw topic labels to their canonical form. Returns rows changed."""
    factory = async_session_factory()
    updated = 0
    async with factory() as session:
        result = await session.execute(select(KnowledgeEmbedding))
        rows = result.scalars().all()
        for row in rows:
            metadata = row.embedding_metadata or {}
            normalized = normalize_metadata_topic(metadata)
            if normalized == metadata:
                continue
            updated += 1
            if not dry_run:
                # Reassign the whole dict so SQLAlchemy's JSON type marks it dirty.
                row.embedding_metadata = normalized
            if updated % batch_size == 0 and not dry_run:
                await session.flush()
        if not dry_run:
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
