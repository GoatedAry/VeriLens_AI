"""Lazy-loaded Sentence Transformer embedding adapter with revision tracking."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Any

import torch

from app.config import Settings

logger = logging.getLogger(__name__)


class EmbeddingModelUnavailableError(RuntimeError):
    """Raised when the configured Sentence Transformer model cannot be loaded."""


@lru_cache(maxsize=2)
def _load_sentence_transformer(model_name: str, device: str) -> tuple[Any, str, int]:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_name, device=device)
    dim_fn = getattr(model, "get_embedding_dimension", None) or getattr(
        model, "get_sentence_embedding_dimension", None
    )
    dim = int((dim_fn() if dim_fn else None) or 384)
    revision = f"{model_name}@dim{dim}"
    return model, revision, dim


def get_embedding_device() -> str:
    """Use CPU by default; use CUDA GPU only if explicitly available."""
    return "cuda" if torch.cuda.is_available() else "cpu"


def embed_passages(texts: list[str], settings: Settings) -> tuple[list[list[float]], str]:
    """Encode texts into normalized float vectors using Sentence Transformers."""
    if not texts:
        return [], f"{settings.embedding_model}@empty"

    if os.environ.get("VERILENS_OFFLINE_HASH_EMBEDDINGS") == "1":
        if settings.app_mode == "live" or settings.app_env == "production":
            raise EmbeddingModelUnavailableError(
                "Offline hash embeddings fallback is forbidden in live or production mode."
            )
        # Explicit offline test harness flag only; never enabled silently in live mode.
        from mcp_servers.knowledge.server import _deterministic_embed

        return [_deterministic_embed(t) for t in texts], "offline-hash-64"

    device = get_embedding_device()
    try:
        model, revision, _ = _load_sentence_transformer(settings.embedding_model, device)
        arr = model.encode(
            texts,
            batch_size=16,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        vectors = [[float(x) for x in row] for row in arr]
        return vectors, revision
    except Exception as exc:
        raise EmbeddingModelUnavailableError(
            f"Unable to load embedding model '{settings.embedding_model}': {type(exc).__name__}"
        ) from exc
