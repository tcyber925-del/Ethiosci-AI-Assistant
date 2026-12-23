"""Offline RAG retrieval regression gate.

The gate runs fixed queries against the curriculum corpus snapshot in
``data/vectors_new/chroma.sqlite3`` (BM25 path) and compares the result with a
version-controlled baseline. See ``docs/rag-evaluation.md``.
"""

from evaluation.rag.corpus import CorpusChunk, load_chroma_corpus
from evaluation.rag.gate import (
    DEFAULT_BASELINE,
    DEFAULT_DATASET,
    RETRIEVAL_PATH,
    RetrievalGateError,
    compare_to_baseline,
    run_retrieval_gate,
    write_retrieval_report,
)

__all__ = [
    "CorpusChunk",
    "DEFAULT_BASELINE",
    "DEFAULT_DATASET",
    "RETRIEVAL_PATH",
    "RetrievalGateError",
    "compare_to_baseline",
    "load_chroma_corpus",
    "run_retrieval_gate",
    "write_retrieval_report",
]
