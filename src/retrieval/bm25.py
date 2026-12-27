"""BM25 sparse retrieval module for hybrid search.

Maintains a parallel BM25 index over the same text chunks stored in the
pgvector-backed VectorStore. Persisted to disk via pickle for fast reload.
"""

import asyncio
import os
import pickle
import re
import tempfile
from typing import Optional

import structlog
from rank_bm25 import BM25Okapi

from src.observability.rag_metrics import (
    record_bm25_index_cleared,
    record_bm25_not_found,
    record_bm25_unreadable,
)
from src.rag.topic import normalize_topic

logger = structlog.get_logger()

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_INDEX_PATH = os.path.join(_PROJECT_ROOT, "data", "bm25_index.pkl")

_bm25_index_instance = None


_TOKEN_RE = re.compile(r"[^\W_]+")


def _tokenize(text: str) -> list[str]:
    """Unicode-aware tokenizer: lowercase, split words, drop one-char tokens."""
    text = text.lower()
    tokens = _TOKEN_RE.findall(text)
    return [t for t in tokens if len(t) > 1]


def get_bm25_index(persist_path: str = DEFAULT_INDEX_PATH) -> "BM25Index":
    global _bm25_index_instance
    if _bm25_index_instance is None:
        _bm25_index_instance = BM25Index(persist_path=persist_path)
    return _bm25_index_instance


def clear_bm25_index():
    global _bm25_index_instance
    if _bm25_index_instance is not None:
        _bm25_index_instance.clear()
    _bm25_index_instance = None


class BM25Index:
    """Wraps rank-bm25 with persistence and metadata tracking."""

    def __init__(self, persist_path: str = DEFAULT_INDEX_PATH):
        self.persist_path = persist_path
        self._bm25: Optional[BM25Okapi] = None
        self._corpus: list[list[str]] = []
        self._doc_ids: list[str] = []
        self._metadatas: list[dict] = []
        # Fingerprint of the vector store this index was built from. Used to
        # detect stale pickles after re-ingestion or deletion.
        self._stamp: Optional[str] = None
        # Serializes staleness checks, rebuilds and searches over this shared
        # singleton; recreated per event loop (an asyncio.Lock binds to one).
        self._rebuild_lock: Optional[asyncio.Lock] = None
        self._rebuild_lock_loop = None

    def rebuild_lock(self) -> asyncio.Lock:
        """Process-wide lock for operations that mutate or read the index."""
        loop = asyncio.get_running_loop()
        if self._rebuild_lock is None or self._rebuild_lock_loop is not loop:
            self._rebuild_lock = asyncio.Lock()
            self._rebuild_lock_loop = loop
        return self._rebuild_lock

    def build(
        self,
        documents: list[str],
        ids: list[str],
        metadatas: list[dict],
        stamp: Optional[str] = None,
    ):
        """Build BM25 index from raw documents."""
        self._corpus = [_tokenize(doc) for doc in documents]
        self._doc_ids = ids
        self._metadatas = metadatas
        self._bm25 = BM25Okapi(self._corpus)
        self._stamp = stamp
        self._save()
        logger.info("bm25_index_built", num_docs=len(documents), stamp=stamp)

    def search(
        self,
        query: str,
        n_results: int = 20,
        grade_level: Optional[int] = None,
        source_type: Optional[str] = None,
        subject: Optional[str] = None,
        topic: Optional[str] = None,
    ) -> list[dict]:
        """Search BM25 index, optionally filtered by metadata.

        Returns list of {doc_id, content, score, metadata}.
        """
        if self._bm25 is None:
            self._load()
            if self._bm25 is None:
                return []

        query_tokens = _tokenize(query)
        scores = self._bm25.get_scores(query_tokens)

        candidates = []
        for i, score in enumerate(scores):
            meta = self._metadatas[i] if i < len(self._metadatas) else {}
            if grade_level and meta.get("grade_level") != grade_level:
                continue
            if source_type and meta.get("source_type") != source_type:
                continue
            # Legacy chunks without a subject are biology
            if subject and meta.get("subject", "biology") != subject:
                continue
            # Compare normalized forms so a legacy raw label ("3.1
            # Carbohydrates") still matches a normalized query ("carbohydrates").
            if topic and normalize_topic(meta.get("topic")) != normalize_topic(topic):
                continue
            candidates.append(
                {
                    "doc_id": self._doc_ids[i] if i < len(self._doc_ids) else "",
                    "score": float(score),
                    "metadata": meta,
                    "index": i,
                }
            )

        candidates.sort(key=lambda x: float(x["score"]), reverse=True)
        return candidates[:n_results]

    def get_documents(self, indices: list[int]) -> list[str]:
        """Retrieve original document texts by corpus index."""
        if self._bm25 is None:
            self._load()
        result = []
        for idx in indices:
            if idx < len(self._corpus):
                result.append(" ".join(self._corpus[idx]))
        return result

    def get_document_text(self, index: int) -> str:
        """Get the original text for a corpus index."""
        if self._bm25 is None:
            self._load()
        if index < len(self._corpus):
            return " ".join(self._corpus[index])
        return ""

    @property
    def doc_ids(self) -> list[str]:
        return self._doc_ids

    @property
    def metadatas(self) -> list[dict]:
        return self._metadatas

    @property
    def corpus(self) -> list[list[str]]:
        return self._corpus

    @property
    def stamp(self) -> Optional[str]:
        return self._stamp

    def is_stale(self, stamp: Optional[str]) -> bool:
        """True when the persisted/in-memory index was not built from ``stamp``."""
        if stamp is None:
            # A caller without a fingerprint must not be told the index is fresh.
            return True
        if self._bm25 is None:
            try:
                self._load()
            except Exception:
                # Missing/corrupt/partially-written pickle: rebuild, never serve it.
                record_bm25_unreadable()
                logger.warning("bm25_index_unreadable", path=self.persist_path)
                return True
        return self._stamp != stamp

    def _save(self):
        directory = os.path.dirname(self.persist_path) or "."
        os.makedirs(directory, exist_ok=True)
        # Unique temp file per writer: a fixed ".tmp" name races between the API,
        # CLI and cron, and can publish a truncated pickle.
        fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".bm25-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                pickle.dump(
                    {
                        "corpus": self._corpus,
                        "doc_ids": self._doc_ids,
                        "metadatas": self._metadatas,
                        "stamp": self._stamp,
                    },
                    f,
                )
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.persist_path)
        except BaseException:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise

    def _load(self):
        if not os.path.exists(self.persist_path):
            record_bm25_not_found()
            logger.warning("bm25_index_not_found", path=self.persist_path)
            return
        with open(self.persist_path, "rb") as f:
            data = pickle.load(f)
        self._corpus = data["corpus"]
        self._doc_ids = data["doc_ids"]
        self._metadatas = data["metadatas"]
        # Older pickles have no stamp, so they are treated as stale.
        self._stamp = data.get("stamp")
        self._bm25 = BM25Okapi(self._corpus)
        logger.info("bm25_index_loaded", num_docs=len(self._corpus), stamp=self._stamp)

    def exists(self) -> bool:
        return os.path.exists(self.persist_path)

    def clear(self):
        if os.path.exists(self.persist_path):
            try:
                os.remove(self.persist_path)
            except OSError:
                pass
        self._bm25 = None
        self._corpus = []
        self._doc_ids = []
        self._metadatas = []
        self._stamp = None
        record_bm25_index_cleared()
        logger.info("bm25_index_cleared")
