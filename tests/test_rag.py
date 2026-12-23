from unittest.mock import AsyncMock, MagicMock

import pytest

from src.rag import retriever as retriever_module
from src.rag.embedder import Embedder
from src.rag.retriever import Retriever


@pytest.mark.asyncio
async def test_embedder_ollama_fallback(mock_router):
    embedder = Embedder(router=mock_router)
    result = await embedder.embed_text("What is photosynthesis?", use_ollama=True)
    assert isinstance(result, list)
    assert len(result) == 384
    assert all(isinstance(x, float) for x in result)


@pytest.mark.asyncio
async def test_retriever_retrieve(mock_router, mock_retriever):
    retriever = Retriever(
        embedder=Embedder(router=mock_router),
        vector_store=mock_retriever,
    )
    retriever.vector_store = AsyncMock()
    retriever.vector_store.query.return_value = {
        "documents": ["Test curriculum content"],
        "metadatas": [{"topic": "Cell Biology", "grade_level": 10}],
        "distances": [0.05],
        "ids": ["1"],
    }

    results = await retriever.retrieve("What is a cell?", grade_level=10, topic="Cell Biology")
    assert len(results) > 0
    assert "content" in results[0]
    assert "metadata" in results[0]


@pytest.mark.asyncio
async def test_retrieve_keeps_topic_filter_when_it_matches(monkeypatch):
    retriever = Retriever()
    retriever.embedder = AsyncMock()
    retriever.embedder.embed_text.return_value = [0.1] * 384
    retriever.vector_store = AsyncMock()
    retriever.vector_store.query.return_value = {
        "documents": ["Cell curriculum content"],
        "metadatas": [{"topic": "Cell Biology", "grade_level": 10}],
        "distances": [0.05],
        "ids": ["1"],
    }
    logger = MagicMock()
    monkeypatch.setattr(retriever_module, "logger", logger)

    results = await retriever.retrieve("What is a cell?", grade_level=10, topic="Cell Biology")

    assert len(results) == 1
    retriever.vector_store.query.assert_awaited_once()
    where = retriever.vector_store.query.call_args.kwargs["where"]
    assert where == {
        "$and": [
            {"grade_level": {"$eq": 10}},
            {"topic": {"$eq": "cell biology"}},
        ]
    }
    logger.warning.assert_not_called()


@pytest.mark.asyncio
async def test_retrieve_falls_back_and_logs_when_topic_matches_nothing(monkeypatch):
    retriever = Retriever()
    retriever.embedder = AsyncMock()
    retriever.embedder.embed_text.return_value = [0.1] * 384
    retriever.vector_store = AsyncMock()
    retriever.vector_store.query.side_effect = [
        {"documents": [], "metadatas": [], "distances": [], "ids": []},
        {
            "documents": ["Grade-wide content"],
            "metadatas": [{"grade_level": 10}],
            "distances": [0.2],
            "ids": ["1"],
        },
    ]
    logger = MagicMock()
    monkeypatch.setattr(retriever_module, "logger", logger)

    results = await retriever.retrieve(
        "What is a cell?", grade_level=10, topic="Topic Not In Corpus"
    )

    assert len(results) == 1
    assert retriever.vector_store.query.await_count == 2
    assert retriever.vector_store.query.call_args.kwargs["where"] == {"grade_level": {"$eq": 10}}
    logger.warning.assert_called_once()
    assert logger.warning.call_args.args[0] == "topic_filter_excluded_all"
    assert logger.warning.call_args.kwargs["topic"] == "topic not in corpus"


@pytest.mark.asyncio
async def test_topic_fallback_preserves_subject_filter(monkeypatch):
    retriever = Retriever()
    retriever.embedder = AsyncMock()
    retriever.embedder.embed_text.return_value = [0.1] * 384
    retriever.vector_store = AsyncMock()
    retriever.vector_store.query.side_effect = [
        {"documents": [], "metadatas": [], "distances": [], "ids": []},
        {
            "documents": ["Biology content"],
            "metadatas": [{"grade_level": 10}],
            "distances": [0.2],
            "ids": ["1"],
        },
    ]
    monkeypatch.setattr(retriever_module, "logger", MagicMock())

    await retriever.retrieve(
        "What is a cell?", grade_level=10, topic="Missing", subject="Biology"
    )

    where = retriever.vector_store.query.call_args.kwargs["where"]
    # Only the topic predicate is dropped; subject must survive the fallback.
    assert where == {
        "$and": [
            {"grade_level": {"$eq": 10}},
            {"subject": {"$eq": "biology"}},
        ]
    }


@pytest.mark.asyncio
async def test_format_context():
    retriever = Retriever()
    docs = [
        {
            "content": "Cell theory states...",
            "metadata": {"topic": "Cell Biology", "grade_level": 10},
            "score": 0.95,
            "id": "1",
        },
        {
            "content": "Mitosis is...",
            "metadata": {"topic": "Cell Division", "grade_level": 11},
            "score": 0.90,
            "id": "2",
        },
    ]
    context = retriever.format_context(docs)
    assert "[Source 1]" in context
    assert "[Source 2]" in context
    assert "Cell theory" in context
    assert "Mitosis" in context
