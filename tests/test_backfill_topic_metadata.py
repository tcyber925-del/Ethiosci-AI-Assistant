"""Backfill normalizes existing topic metadata without loading the whole table."""

import pytest
import pytest_asyncio
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import scripts.backfill_topic_metadata as backfill
from src.database.models import KnowledgeEmbedding
from src.database.session import Base


@pytest_asyncio.fixture
async def backfill_env(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        session.add_all(
            [
                KnowledgeEmbedding(
                    content="chunk a",
                    embedding_metadata={"topic": "3.1 Carbohydrates"},
                ),
                KnowledgeEmbedding(
                    content="chunk b",
                    embedding_metadata={"topic": "Topic 2: Cell Structure"},
                ),
                KnowledgeEmbedding(
                    content="chunk c",
                    embedding_metadata={"topic": "carbohydrates"},
                ),
            ]
        )
        await session.commit()
    monkeypatch.setattr(backfill, "async_session_factory", lambda: factory)
    yield engine, factory
    await engine.dispose()


async def _topics(factory) -> list[str]:
    async with factory() as session:
        rows = (await session.execute(select(KnowledgeEmbedding.embedding_metadata))).scalars().all()
    return sorted(row["topic"] for row in rows)


async def test_backfill_normalizes_topics_in_batches(backfill_env):
    _engine, factory = backfill_env

    updated = await backfill.backfill_topics(batch_size=2)

    assert updated == 2
    assert await _topics(factory) == ["carbohydrates", "carbohydrates", "cell structure"]


async def test_backfill_dry_run_does_not_write(backfill_env):
    _engine, factory = backfill_env

    updated = await backfill.backfill_topics(dry_run=True, batch_size=2)

    assert updated == 2
    assert await _topics(factory) == ["3.1 Carbohydrates", "Topic 2: Cell Structure", "carbohydrates"]


async def test_backfill_reads_only_id_and_metadata(backfill_env):
    engine, _factory = backfill_env
    statements: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _record)
    try:
        await backfill.backfill_topics(batch_size=2)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _record)

    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert selects
    for statement in selects:
        # The heavy columns must never be fetched.
        assert "knowledge_embeddings.content" not in statement
        assert "knowledge_embeddings.embedding" not in statement


@pytest.mark.parametrize("batch_size", [1, 2, 3, 500])
async def test_backfill_batch_size_does_not_change_result(backfill_env, batch_size):
    _engine, factory = backfill_env

    updated = await backfill.backfill_topics(batch_size=batch_size)

    assert updated == 2
    assert await _topics(factory) == ["carbohydrates", "carbohydrates", "cell structure"]
