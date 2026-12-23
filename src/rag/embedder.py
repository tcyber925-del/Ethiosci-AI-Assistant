import asyncio
import contextvars
import gc

import structlog

from src.config import settings
from src.llm.router import ModelRouter
from src.rag.embedding_space import (
    LOCAL_EMBEDDING_MODEL,
    EmbeddingDimensionMismatchError,
    configured_embedding_model,
    validate_embedding_batch,
)

logger = structlog.get_logger()

_local_model = None
_local_backend = None

_LOCAL_MODEL_NAME = LOCAL_EMBEDDING_MODEL
_LOCAL_BATCH_SIZE = 16


def _encode(model, texts, batch_size=_LOCAL_BATCH_SIZE):
    """Encode texts through the fastembed (ONNX runtime) backend."""
    return [v.tolist() for v in model.embed(texts, batch_size=batch_size)]


def _get_or_create_local_model():
    """Load a local fastembed (ONNX runtime) embedder.

    Used only as a fallback when no OpenRouter key is configured. With
    OpenRouter embeddings the model is never loaded in-process, which keeps
    the 512MB free-tier instance firmly under the memory limit.
    """
    global _local_model, _local_backend
    if _local_model is not None:
        return _local_model

    try:
        from fastembed import TextEmbedding

        # threads=1: onnxruntime allocates per-thread workspaces; the
        # Render free tier has multiple vCPUs but only 512Mi RAM, so the
        # default thread count OOMs the process during batch embedding.
        _local_model = TextEmbedding(model_name=_LOCAL_MODEL_NAME, threads=1)
        _local_backend = "fastembed"
        logger.info("local_embedder_loaded", backend="fastembed")
    except Exception:
        logger.warning(
            "fastembed unavailable, will use OpenRouter/Ollama for embeddings", exc_info=True
        )
    return _local_model


def _get_or_create_sentence_transformer():
    """Backwards-compatible alias for preloading the local embedder."""
    return _get_or_create_local_model()


class Embedder:
    def __init__(self, router: ModelRouter = None, force_ollama: bool = False):
        self.router = router or ModelRouter()
        self._force_ollama = force_ollama
        self._local_dim = settings.embedding_dimension
        # Identity of the last embedding produced in this context. The backend
        # can change at runtime (OpenRouter key present/absent, fastembed
        # fallback), so the configured default is only a fallback. This is
        # context-local, not instance state: one Embedder is shared process-wide
        # and asyncio tasks (concurrent searches, API requests) each get an
        # isolated copy, so a concurrent call cannot overwrite another's model.
        self._identity_var: contextvars.ContextVar[tuple[str | None, int | None]] = (
            contextvars.ContextVar(f"embedding_identity_{id(self)}", default=(None, None))
        )

    def _models_from_router(self, expected: int) -> list[str]:
        """Models the router used for its latest call, one per vector if known."""
        models = getattr(self.router, "last_embedding_models", None)
        if isinstance(models, list):
            known = [m for m in models if isinstance(m, str) and m]
            if known:
                return known
        actual = getattr(self.router, "last_embedding_model", None)
        if isinstance(actual, str) and actual:
            return [actual] * expected
        return []

    @staticmethod
    def _single_model(models: list[str]) -> str | None:
        """Return the shared model of a call, raising if a fallback split it."""
        unique = sorted({m for m in models if m})
        if len(unique) > 1:
            raise EmbeddingDimensionMismatchError(
                "Embedding batch mixes vectors from multiple models "
                f"{unique}; a provider fallback happened mid-batch. Re-embed the "
                "batch with one model before storing or querying."
            )
        return unique[0] if unique else None

    def _record(
        self,
        embeddings: list[list[float]],
        model: str,
        models: list[str] | None = None,
    ) -> None:
        # An empty batch produced no vectors: do not claim a backend for it.
        if not embeddings:
            return
        # A single batch must not mix dimensions, whatever the provider did.
        validate_embedding_batch(embeddings)
        dimension = len(embeddings[0])
        # The router may have fallen back (OpenRouter -> Ollama); record the
        # model that actually ran and reject a batch that mixed several.
        resolved = self._single_model(models or []) or model
        self._identity_var.set((resolved, dimension))

    @property
    def dimension(self) -> int:
        _, dimension = self._identity_var.get()
        return dimension or self._local_dim

    @property
    def model_name(self) -> str:
        model, _ = self._identity_var.get()
        return model or configured_embedding_model(self._force_ollama)

    def _get_local_model(self):
        return _get_or_create_local_model()

    def _use_openrouter(self) -> bool:
        return bool(settings.openrouter_api_key) and not self._force_ollama

    async def embed_text(self, text: str, use_ollama: bool = False) -> list[float]:
        if use_ollama or self._force_ollama:
            embedding = await self.router.generate_embedding(text, ollama_only=True)
            self._record(
                [embedding], settings.ollama_embed_model, models=self._models_from_router(1)
            )
            return embedding

        if self._use_openrouter():
            embeddings = await self.router.generate_embeddings([text])
            self._record(
                embeddings,
                settings.openrouter_embed_model,
                models=self._models_from_router(len(embeddings)),
            )
            return embeddings[0]

        model = self._get_local_model()
        if model:
            loop = asyncio.get_running_loop()
            embedding = await loop.run_in_executor(
                None, lambda: _encode(model, [text], batch_size=1)[0]
            )
            self._record([embedding], _LOCAL_MODEL_NAME)
            return embedding

        embedding = await self.router.generate_embedding(text)
        self._record(
            [embedding],
            configured_embedding_model(),
            models=self._models_from_router(1),
        )
        return embedding

    async def _embed_with_fallback(self, texts: list[str]) -> list[list[float]]:
        """Re-embed a batch one text at a time when the provider dropped items."""
        embeddings: list[list[float]] = []
        models: list[str] = []
        for text in texts:
            emb = await self.router.generate_embeddings([text])
            if not emb:
                emb = [await self.router.generate_embedding(text)]
            embeddings.append(emb[0])
            model = self._single_model(self._models_from_router(1))
            if model:
                models.append(model)
        # Reject a batch that a provider fallback split across models, even
        # when the two models share a dimension.
        self._single_model(models)
        return embeddings

    async def embed_batch(
        self, texts: list[str], batch_size: int = 16, use_ollama: bool = False
    ) -> list[list[float]]:
        if use_ollama or self._force_ollama:
            per_text: list[list[float]] = []
            models: list[str] = []
            for text in texts:
                per_text.append(await self.embed_text(text, use_ollama=True))
                models.append(self.model_name)
            # Aggregate the whole batch: a provider flip mid-loop must not be
            # stored under the last model's name.
            self._record(per_text, settings.ollama_embed_model, models=models)
            return per_text

        if self._use_openrouter():
            batched: list[list[float]] = []
            used_models: list[str] = []
            for i in range(0, len(texts), batch_size):
                chunk = texts[i : i + batch_size]
                embeddings = await self.router.generate_embeddings(list(chunk))
                if len(embeddings) != len(chunk):
                    logger.warning(
                        "embed_batch_length_mismatch",
                        expected=len(chunk),
                        got=len(embeddings),
                        offset=i,
                    )
                    embeddings = await self._embed_with_fallback(list(chunk))
                used_models.extend(self._models_from_router(len(embeddings)))
                batched.extend(embeddings)
                gc.collect()
            self._record(batched, settings.openrouter_embed_model, models=used_models)
            return batched

        model = self._get_local_model()
        if model:
            loop = asyncio.get_running_loop()
            out: list[list[float]] = []
            for i in range(0, len(texts), batch_size):
                chunk = texts[i : i + batch_size]
                emb = await loop.run_in_executor(
                    None, lambda c=chunk: _encode(model, c, batch_size=_LOCAL_BATCH_SIZE)
                )
                out.extend(emb)
                if i % (batch_size * 8) == 0:
                    gc.collect()
            self._record(out, _LOCAL_MODEL_NAME)
            return out

        fallback: list[list[float]] = []
        models = []
        for text in texts:
            fallback.append(await self.embed_text(text, use_ollama=True))
            models.append(self.model_name)
        self._record(fallback, settings.ollama_embed_model, models=models)
        return fallback
