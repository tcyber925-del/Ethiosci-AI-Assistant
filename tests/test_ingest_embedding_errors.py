"""Ingestion must not downgrade embedding-space configuration errors."""

from unittest.mock import AsyncMock

import pytest

from scripts import ingest_curriculum
from src.rag.embedding_space import EmbeddingDimensionMismatchError


async def test_process_file_surfaces_embedding_dimension_mismatch(tmp_path, monkeypatch):
    source = tmp_path / "sample.txt"
    source.write_text("Cells are the basic unit of life.", encoding="utf-8")

    def fake_chunk_text(text, source_type="student_textbook"):
        return [
            {
                "text": (
                    "Cells are the basic unit of life and all living organisms "
                    "are composed of one or more cells. "
                )
                * 2,
                "section": "1.1 Cells",
                "unit": "Unit 1: Cells",
                "topic": "cell",
                "heading": "Cells",
            }
        ]

    monkeypatch.setattr(ingest_curriculum, "chunk_text", fake_chunk_text)

    embedder = AsyncMock()
    embedder.model_name = "test-model"
    embedder.embed_batch.return_value = [[0.1, 0.2]]
    store = AsyncMock()
    store.add_documents.side_effect = EmbeddingDimensionMismatchError(
        "stored dimension 1024 does not match query dimension 2048"
    )

    file_info = {
        "filepath": str(source),
        "grade_level": 10,
        "source_type": "student_textbook",
        "filename": "sample.txt",
        "subject": "biology",
    }

    with pytest.raises(EmbeddingDimensionMismatchError):
        await ingest_curriculum.process_file(file_info, embedder, store, use_pymupdf=False)


async def test_process_file_propagates_embedding_mismatch_from_extraction(monkeypatch, tmp_path):
    def fail_extract(*args, **kwargs):
        raise EmbeddingDimensionMismatchError("configured dimension changed")

    monkeypatch.setattr(ingest_curriculum, "extract_text_from_pdf", fail_extract)
    file_info = {
        "filepath": str(tmp_path / "sample.pdf"),
        "grade_level": 10,
        "source_type": "student_textbook",
        "filename": "sample.pdf",
        "subject": "biology",
    }

    with pytest.raises(EmbeddingDimensionMismatchError):
        await ingest_curriculum.process_file(
            file_info, AsyncMock(), AsyncMock(), use_pymupdf=True
        )
