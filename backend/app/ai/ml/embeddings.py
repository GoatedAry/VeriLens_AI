"""Lazy-loaded Sentence Transformer embedding adapter with revision tracking."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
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


def resolve_cached_hf_revision(model_name: str, fallback: str = "loaded") -> str:
    """Resolve immutable HuggingFace snapshot commit SHA from local cache if available."""
    cache_roots: list[Path] = []
    if os.environ.get("HUGGINGFACE_HUB_CACHE"):
        cache_roots.append(Path(os.environ["HUGGINGFACE_HUB_CACHE"]))
    if os.environ.get("HF_HOME"):
        cache_roots.append(Path(os.environ["HF_HOME"]) / "hub")
    cache_roots.append(Path.home() / ".cache" / "huggingface" / "hub")

    repo_dir = f"models--{model_name.replace('/', '--')}"
    for root in cache_roots:
        ref_file = root / repo_dir / "refs" / "main"
        if ref_file.is_file():
            try:
                sha = ref_file.read_text(encoding="utf-8").strip()
                if sha:
                    return sha
            except OSError:
                continue
    return fallback


def _resolve_cached_embedding_dim(model_name: str, snapshot_sha: str) -> int | None:
    """Read hidden_size from the cached model config.json without loading model weights."""
    import json

    cache_roots: list[Path] = []
    if os.environ.get("HUGGINGFACE_HUB_CACHE"):
        cache_roots.append(Path(os.environ["HUGGINGFACE_HUB_CACHE"]))
    if os.environ.get("HF_HOME"):
        cache_roots.append(Path(os.environ["HF_HOME"]) / "hub")
    cache_roots.append(Path.home() / ".cache" / "huggingface" / "hub")

    repo_dir = f"models--{model_name.replace('/', '--')}"
    for root in cache_roots:
        cfg_path = root / repo_dir / "snapshots" / snapshot_sha / "config.json"
        if cfg_path.is_file():
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                dim = cfg.get("hidden_size")
                if isinstance(dim, int) and dim > 0:
                    return dim
            except (OSError, json.JSONDecodeError):
                continue
    return None


def get_embedding_model_metadata(settings: Settings) -> dict[str, Any]:
    """Return model identity, immutable cached snapshot revision, and resolved dimension."""
    sha = resolve_cached_hf_revision(settings.embedding_model, fallback="unknown")
    dim = (
        _resolve_cached_embedding_dim(settings.embedding_model, sha) if sha != "unknown" else None
    )
    index_rev = (
        f"{settings.embedding_model}@dim{dim}"
        if dim is not None
        else f"{settings.embedding_model}@unknown"
    )
    return {
        "model": settings.embedding_model,
        "snapshot_revision": sha,
        "embedding_dim": dim,
        "index_revision": index_rev,
        "device": get_embedding_device(),
    }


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
