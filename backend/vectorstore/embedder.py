"""
vectorstore/embedder.py
-----------------------
Loads a sentence-transformer model with automatic fallback:
  Primary  : BAAI/bge-code-v1
  Fallback  : microsoft/codebert-base

Exposes:
  get_model()            -> SentenceTransformer (cached singleton)
  embed_texts(texts)     -> np.ndarray of float32, shape (N, D), L2-normalised
  embed_query(query)     -> np.ndarray of float32, shape (1, D), L2-normalised
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache

import numpy as np

logger = logging.getLogger(__name__)

_PRIMARY_MODEL   = "sentence-transformers/all-MiniLM-L6-v2"
_FALLBACK_MODELS = [
    "BAAI/bge-small-en-v1.5",
]


def _get_dim(model) -> int:
    if hasattr(model, "get_embedding_dimension"):
        return model.get_embedding_dimension()
    return model.get_sentence_embedding_dimension()


@lru_cache(maxsize=1)
def get_model():
    """Return a cached SentenceTransformer. Tries models in order."""
    try:
        import torch
        torch.set_num_threads(1)
        if hasattr(torch, "set_grad_enabled"):
            torch.set_grad_enabled(False)
    except Exception:
        pass

    from sentence_transformers import SentenceTransformer  # lazy import

    for model_name in [_PRIMARY_MODEL, *_FALLBACK_MODELS]:
        try:
            logger.info("Loading embedding model: %s", model_name)
            model = SentenceTransformer(model_name)
            dim = _get_dim(model)
            logger.info("Loaded model %s (dim=%d)", model_name, dim)
            return model
        except Exception as exc:
            logger.warning("Could not load %s: %s — trying next.", model_name, exc)

    raise RuntimeError("No embedding model could be loaded.")


def _l2_normalize(arr: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return arr / norms


def _is_low_memory_mode() -> bool:
    """Returns True in constrained 512MB environments (Render / production) unless heavy embeddings are explicitly enabled."""
    if os.environ.get("ENABLE_HEAVY_EMBEDDINGS", "").lower().strip() in ("true", "1", "yes"):
        return False
    if os.environ.get("LOW_MEMORY_MODE", "").lower().strip() in ("true", "1", "yes"):
        return True
    if os.environ.get("RENDER", "").lower().strip() in ("true", "1", "yes"):
        return True
    if os.environ.get("ENVIRONMENT", "").lower().strip() == "production":
        return True
    return False


def _hash_embed(texts: list[str], dim: int = 384) -> np.ndarray:
    """Deterministic lightweight feature embedding (<1 MB RAM) for 512 MB environments."""
    import zlib
    if not texts:
        return np.zeros((0, dim), dtype=np.float32)
    vectors = np.zeros((len(texts), dim), dtype=np.float32)
    for i, t in enumerate(texts):
        words = t.split()
        if not words:
            continue
        for w in words:
            h = zlib.crc32(w.encode("utf-8")) % dim
            vectors[i, h] += 1.0
    return _l2_normalize(vectors)


def embed_texts(texts: list[str]) -> np.ndarray:
    """Encode a list of texts → float32 array, L2-normalised (for inner-product == cosine)."""
    if not texts:
        return np.zeros((0, 384), dtype=np.float32)
    if _is_low_memory_mode():
        return _hash_embed(texts)
    try:
        import torch
        with torch.no_grad():
            model = get_model()
            vecs = model.encode(
                texts,
                batch_size=8,
                show_progress_bar=False,
                normalize_embeddings=False,
                convert_to_numpy=True,
            ).astype(np.float32)
            res = _l2_normalize(vecs)
        import gc
        gc.collect()
        return res
    except Exception as exc:
        logger.warning("Sentence-transformer embedding failed (%s), using lightweight fallback", exc)
        return _hash_embed(texts)


def embed_query(query: str) -> np.ndarray:
    """Encode a single query string → float32 array shape (1, D)."""
    return embed_texts([query])
