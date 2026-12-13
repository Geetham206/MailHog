"""Text embeddings with fastembed (BAAI/bge-small-en-v1.5, 384-d). The model is baked into the image."""

from __future__ import annotations

import threading

from resolve.core.settings import get_settings

DIM = 384
_model = None
_lock = threading.Lock()


def _get_model():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                from fastembed import TextEmbedding

                s = get_settings()
                kwargs = {"cache_dir": s.fastembed_cache_path} if s.fastembed_cache_path else {}
                _model = TextEmbedding(s.embedding_model, **kwargs)
    return _model


def embed(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    model = _get_model()
    with _lock:  # onnxruntime sessions are not guaranteed thread-safe across fastembed versions
        vectors = list(model.embed([t or " " for t in texts]))
    return [[float(x) for x in v] for v in vectors]
