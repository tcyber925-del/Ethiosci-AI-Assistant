"""
VectorStoreAdapter — hybrid search over pgvector (dense) + BM25 (sparse) + reranking.

All retrieval-adjacent code goes through this interface, so the vector store
backend can be swapped without touching agents or ingestion.
"""

import asyncio
import time
from typing import Optional

import structlog

from src.observability.rag_metrics import (
    record_bm25_built_from_store,
    record_bm25_no_documents,
    record_bm25_rebuild_duration,
    record_bm25_rebuild_failed,
)
from src.rag.embedder import Embedder
from src.rag.embedding_space import EmbeddingDimensionMismatchError
from src.rag.topic import normalize_topic
from src.rag.vector_store import VectorStore
from src.retrieval.bm25 import BM25Index, get_bm25_index
from src.retrieval.reranker import Reranker

logger = structlog.get_logger()


class RetrievalResult:
    def __init__(self, content: str, metadata: dict, score: float, source_id: str):
        self.content = content
        self.metadata = metadata
        self.score = score
        self.source_id = source_id


class RetrievalFilter:
    def __init__(
        self,
        grade_level: Optional[int] = None,
        topic: Optional[str] = None,
        unit: Optional[str] = None,
        source_type: Optional[str] = None,
        language: str = "en",
        subject: Optional[str] = None,
    ):
        self.grade_level = grade_level
        self.topic = normalize_topic(topic) or None
        self.unit = unit
        self.source_type = source_type
        self.language = language
        self.subject = subject.lower() if subject else None

    def to_metadata_filter(self) -> Optional[dict]:
        """Build a vector-store metadata filter from the retrieval constraints."""
        filters = []
        if self.grade_level:
            filters.append({"grade_level": {"$eq": self.grade_level}})
        if self.topic:
            filters.append({"topic": {"$eq": self.topic}})
        if self.unit:
            filters.append({"unit": {"$eq": self.unit}})
        if self.source_type:
            filters.append({"source_type": {"$eq": self.source_type}})
        if self.language and self.language != "en":
            filters.append({"language": {"$eq": self.language}})
        if self.subject:
            filters.append({"subject": {"$eq": self.subject}})

        if not filters:
            return None
        if len(filters) == 1:
            return filters[0]
        return {"$and": filters}


class VectorStoreAdapter:
    def __init__(
        self,
        embedder: Optional[Embedder] = None,
        vector_store: Optional[VectorStore] = None,
        bm25_index: Optional[BM25Index] = None,
        reranker: Optional[Reranker] = None,
        use_hybrid: bool = True,
        dense_weight: float = 0.6,
        bm25_weight: float = 0.4,
    ):
        self.vector_store = vector_store or VectorStore()
        self.embedder = embedder or Embedder()

        self.bm25_index = bm25_index or get_bm25_index()
        self.reranker = reranker or Reranker()
        self.use_hybrid = use_hybrid
        self.dense_weight = dense_weight
        self.bm25_weight = bm25_weight
        # Set after the first dense failure so a request does not retry a dead
        # embedding provider for every grade-level search round.
        self._dense_unavailable = False

    async def search(
        self,
        query: str,
        n_results: int = 3,
        filter_obj: Optional[RetrievalFilter] = None,
    ) -> list[RetrievalResult]:
        if self.use_hybrid:
            return await self._hybrid_search(query, n_results, filter_obj)
        return await self._dense_search(query, n_results, filter_obj)

    async def _hybrid_search(
        self,
        query: str,
        n_results: int,
        filter_obj: Optional[RetrievalFilter],
    ) -> list[RetrievalResult]:
        """Hybrid: dense (pgvector) + sparse (BM25) → merge → rerank → top-k."""
        grade_level = filter_obj.grade_level if filter_obj else None
        source_type = filter_obj.source_type if filter_obj else None
        subject = filter_obj.subject if filter_obj else None
        topic = filter_obj.topic if filter_obj else None

        fetch_k = max(n_results * 2, 10)

        # Dense retrieval depends on an external embedding provider. When that
        # provider is unavailable (no credits, missing endpoint, invalid model),
        # still answer from the lexical BM25 index instead of failing the request.
        dense_results: list[dict] = []
        if not self._dense_unavailable:
            try:
                dense_results = await self._dense_search_raw(query, fetch_k, filter_obj)
            except EmbeddingDimensionMismatchError:
                # A provider/model switch changed the vector size: surface the
                # actionable error instead of hiding it behind a BM25 fallback.
                raise
            except Exception:
                self._dense_unavailable = True
                logger.warning(
                    "dense_search_failed_using_bm25",
                    query_preview=query[:50],
                    exc_info=True,
                )

        bm25_results = await self._bm25_search_raw(
            query, fetch_k, grade_level, source_type, subject, topic
        )

        merged = self._merge_results(dense_results, bm25_results)

        reranked = await asyncio.to_thread(
            self.reranker.rerank, query, merged, top_k=n_results
        )

        return [
            RetrievalResult(
                content=r["content"],
                metadata=r.get("metadata", {}),
                score=r.get("score", 0.0),
                source_id=r.get("doc_id", r.get("source_id", "")),
            )
            for r in reranked
        ]

    async def _dense_search(
        self,
        query: str,
        n_results: int,
        filter_obj: Optional[RetrievalFilter],
    ) -> list[RetrievalResult]:
        """Pure dense search (original behavior)."""
        query_embedding = await self.embedder.embed_text(query)
        where = filter_obj.to_metadata_filter() if filter_obj else None

        results = await self.vector_store.query(
            query_embedding=query_embedding,
            n_results=n_results,
            where=where,
            query_model=self.embedder.model_name,
        )

        retrieved = []
        for i in range(len(results["documents"])):
            retrieved.append(
                RetrievalResult(
                    content=results["documents"][i],
                    metadata=results["metadatas"][i] if i < len(results["metadatas"]) else {},
                    score=1.0 - results["distances"][i] if i < len(results["distances"]) else 0.0,
                    source_id=results["ids"][i] if i < len(results["ids"]) else "",
                )
            )

        logger.info("adapter_search_dense", query_preview=query[:50], results=len(retrieved))
        return retrieved

    async def _dense_search_raw(
        self,
        query: str,
        n_results: int,
        filter_obj: Optional[RetrievalFilter],
    ) -> list[dict]:
        """Dense search returning raw dicts for merging."""
        query_embedding = await self.embedder.embed_text(query)
        where = filter_obj.to_metadata_filter() if filter_obj else None

        results = await self.vector_store.query(
            query_embedding=query_embedding,
            n_results=n_results,
            where=where,
            query_model=self.embedder.model_name,
        )

        retrieved = []
        for i in range(len(results["documents"])):
            retrieved.append(
                {
                    "content": results["documents"][i],
                    "metadata": results["metadatas"][i] if i < len(results["metadatas"]) else {},
                    "dense_score": (
                        1.0 - results["distances"][i] if i < len(results["distances"]) else 0.0
                    ),
                    "doc_id": results["ids"][i] if i < len(results["ids"]) else "",
                }
            )
        return retrieved

    async def _store_fingerprint(self) -> str:
        """Signature of the backing store, compared against the BM25 pickle stamp."""
        return await self.vector_store._get_pg().fingerprint()

    async def _bm25_search_raw(
        self,
        query: str,
        n_results: int,
        grade_level: Optional[int] = None,
        source_type: Optional[str] = None,
        subject: Optional[str] = None,
        topic: Optional[str] = None,
    ) -> list[dict]:
        """BM25 search returning raw dicts for merging."""
        try:
            stamp = await self._store_fingerprint()
        except Exception:
            # A fingerprint failure must not take down hybrid search: the dense
            # results are still usable, so degrade to "no BM25 results".
            logger.exception("bm25_fingerprint_failed")
            return []
        # The BM25 index is a process-wide singleton: hold its lock across the
        # freshness check, any rebuild, the search and the metadata read so a
        # concurrent request never sees it cleared or half-built.
        async with self.bm25_index.rebuild_lock():
            if not self.bm25_index.exists() or await asyncio.to_thread(
                self.bm25_index.is_stale, stamp
            ):
                try:
                    await self.build_bm25_index(stamp=stamp)
                except Exception:
                    logger.exception("bm25_lazy_build_failed")
                # Never answer from an index that no longer matches the store: a
                # failed rebuild must not resurrect deleted chunks.
                if not self.bm25_index.exists() or await asyncio.to_thread(
                    self.bm25_index.is_stale, stamp
                ):
                    return []

            try:
                bm25_results = await asyncio.to_thread(
                    self.bm25_index.search,
                    query,
                    n_results,
                    grade_level,
                    source_type,
                    subject,
                    topic,
                )
            except Exception:
                logger.exception("bm25_search_failed")
                return []

            retrieved = []
            for r in bm25_results:
                doc_text = self.bm25_index.get_document_text(r["index"])
                retrieved.append(
                    {
                        "content": doc_text,
                        "metadata": r.get("metadata", {}),
                        "bm25_score": r["score"],
                        "doc_id": r["doc_id"],
                    }
                )
            return retrieved

    def _merge_results(
        self,
        dense_results: list[dict],
        bm25_results: list[dict],
    ) -> list[dict]:
        """Merge dense and BM25 results using reciprocal rank fusion + weighted score."""
        doc_map: dict[str, dict] = {}

        for r in dense_results:
            doc_id = r["doc_id"]
            doc_map[doc_id] = {
                "content": r["content"],
                "metadata": r["metadata"],
                "doc_id": doc_id,
                "dense_score": r.get("dense_score", 0.0),
                "bm25_score": 0.0,
            }

        for r in bm25_results:
            doc_id = r["doc_id"]
            if doc_id in doc_map:
                doc_map[doc_id]["bm25_score"] = r.get("bm25_score", 0.0)
            else:
                doc_map[doc_id] = {
                    "content": r["content"],
                    "metadata": r["metadata"],
                    "doc_id": doc_id,
                    "dense_score": 0.0,
                    "bm25_score": r.get("bm25_score", 0.0),
                }

        for doc_id, doc in doc_map.items():
            doc["score"] = (
                self.dense_weight * doc["dense_score"] + self.bm25_weight * doc["bm25_score"]
            )

        merged = sorted(doc_map.values(), key=lambda x: x["score"], reverse=True)
        return merged

    def format_context(self, results: list[RetrievalResult], max_chars: int = 4000) -> str:
        sections = []
        char_count = 0
        for i, r in enumerate(results, 1):
            grade = r.metadata.get("grade_level", "")
            unit = r.metadata.get("unit", "")
            section = r.metadata.get("section", "")
            subtopic = r.metadata.get("subtopic", "")
            topic = r.metadata.get("topic", "")
            page = r.metadata.get("page_number", 0)
            source_type = r.metadata.get("source_type", "")

            header = f"[Source {i}]"
            if grade:
                subject_label = r.metadata.get("subject", "")
                if subject_label:
                    header += f" Grade {grade} {subject_label.title()}"
                else:
                    header += f" Grade {grade}"
            if unit:
                header += f" | {unit}"
            if section:
                header += f" | {section}"
            if subtopic:
                header += f" | {subtopic}"
            if topic:
                header += f" | {topic}"
            if page:
                header += f" | p.{page}"
            if source_type:
                header += f" ({source_type})"

            entry = f"{header}\n{r.content}"
            if char_count + len(entry) > max_chars:
                remaining = max_chars - char_count
                if remaining > 200:
                    sections.append(f"{header}\n{r.content[:remaining]}...")
                break

            sections.append(entry)
            char_count += len(entry)

        citation_instruction = (
            "IMPORTANT: When answering, cite the source for each key point "
            "using this exact format:\n"
            "(Grade X, Unit Y: Title, Section N.N: Name, p. Z)\n"
            "Example: (Grade 10, Unit 3: Biochemical Molecules, "
            "Section 3.1: Carbohydrates, p. 77)\n\n"
        )

        return citation_instruction + "\n\n".join(sections)

    async def count(self) -> int:
        return await self.vector_store.count()

    async def build_bm25_index(self, stamp: Optional[str] = None):
        """Build BM25 index from all documents in the pgvector store."""
        started = time.monotonic()
        try:
            if stamp is None:
                stamp = await self._store_fingerprint()

            all_docs = await self.vector_store._get_pg().get_all()

            # Clear first: an emptied store must not keep serving the old pickle.
            await asyncio.to_thread(self.bm25_index.clear)
            if not all_docs["documents"]:
                record_bm25_no_documents()
                logger.warning("bm25_build_no_documents")
                return

            # Tokenizing and building BM25Okapi is CPU work; keep it off the loop.
            await asyncio.to_thread(
                self.bm25_index.build,
                documents=all_docs["documents"],
                ids=all_docs["ids"],
                metadatas=all_docs["metadatas"],
                stamp=stamp,
            )
            record_bm25_built_from_store()
            logger.info("bm25_built_from_store", count=len(all_docs["documents"]), stamp=stamp)
        except Exception:
            record_bm25_rebuild_failed()
            raise
        finally:
            record_bm25_rebuild_duration((time.monotonic() - started) * 1000)
