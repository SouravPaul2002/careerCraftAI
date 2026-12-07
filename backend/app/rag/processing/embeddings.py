"""
Text embedding utilities using Hugging Face Inference API (`sentence-transformers/all-MiniLM-L6-v2`, 384d).
Avoids loading heavy local ONNX/PyTorch weights in low-memory cloud containers (e.g. Render 512MB free tier),
with an automatic lazy local fallback only when HF_TOKEN is not configured.
"""
import logging
import math
import os
from typing import Any, List

import httpx

from app.config.settings import settings

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = settings.HF_EMBEDDING_MODEL or "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIMENSIONS = 384
HF_ROUTER_BASE = "https://router.huggingface.co/hf-inference/models"

# Lazily initialized fallback so local ONNX runtime is never loaded when HF_TOKEN is active
_lazy_local_fn: Any = None


def _get_hf_token() -> str:
    return (
        settings.HF_TOKEN.strip()
        or os.environ.get("HF_TOKEN", "").strip()
        or os.environ.get("HUGGINGFACEHUB_API_TOKEN", "").strip()
    )


def _normalize_vector(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 0:
        return vec
    return [v / norm for v in vec]


def _coerce_embedding(item: Any) -> List[float]:
    """Convert either a 1D sentence vector or 2D token matrix (mean-pooled) to a normalized 384d list."""
    if not isinstance(item, list) or not item:
        raise ValueError(f"Unexpected embedding payload item: {type(item)}")
    if isinstance(item[0], list):
        # Token-level matrix (seq_len x hidden_dim) -> mean pool
        seq_len = len(item)
        dim = len(item[0])
        pooled = [sum(float(tok[i]) for tok in item) / seq_len for i in range(dim)]
        return _normalize_vector(pooled)
    return _normalize_vector([float(v) for v in item])


def _embed_via_huggingface(texts: List[str], token: str, batch_size: int = 32) -> List[List[float]]:
    model_id = settings.HF_EMBEDDING_MODEL.strip() or "sentence-transformers/all-MiniLM-L6-v2"
    url = f"{HF_ROUTER_BASE}/{model_id}/pipeline/feature-extraction"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    all_embeddings: List[List[float]] = []
    with httpx.Client(timeout=35.0) as client:
        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            resp = client.post(
                url,
                headers=headers,
                json={"inputs": batch, "options": {"wait_for_model": True}},
            )
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, list) or len(data) != len(batch):
                raise ValueError("Unexpected response shape from Hugging Face Inference API")
            for row in data:
                all_embeddings.append(_coerce_embedding(row))
    return all_embeddings


def _embed_via_local_fallback(texts: List[str], batch_size: int = 50) -> List[List[float]]:
    global _lazy_local_fn
    if _lazy_local_fn is None:
        from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

        _lazy_local_fn = DefaultEmbeddingFunction()

    all_embeddings: List[List[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        embeddings = _lazy_local_fn(batch)
        all_embeddings.extend([vec.tolist() for vec in embeddings])
    return all_embeddings


def embed_texts(texts: List[str], batch_size: int = 32) -> List[List[float]]:
    """Generate 384-dimensional embedding vectors via Hugging Face Inference API (with local fallback)."""
    if not texts:
        return []

    hf_token = _get_hf_token()
    if hf_token:
        try:
            return _embed_via_huggingface(texts, token=hf_token, batch_size=batch_size)
        except Exception as err:
            logger.warning(f"Hugging Face embedding API failed ({err}); falling back to local ONNX embeddings.")

    return _embed_via_local_fallback(texts, batch_size=batch_size)


def embed_query(text: str) -> List[float]:
    """Generate a single 384-dimensional embedding vector for a search query."""
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("Query text cannot be empty")
    return embed_texts([cleaned])[0]
