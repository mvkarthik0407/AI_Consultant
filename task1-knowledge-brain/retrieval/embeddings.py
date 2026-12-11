"""Local embedding engine supporting fastembed ONNX or zero-download deterministic dense vectors."""

from __future__ import annotations

import importlib.util
import json
from typing import Sequence

import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer

from app.config import settings


class EmbeddingEngine:
    """Produces fixed-dimension L2-normalized vectors that remain stable across incremental updates."""

    def __init__(self, backend: str | None = None) -> None:
        requested = (backend or settings.kb_embedding_backend).lower()
        self._fastembed_model = None
        if requested in ("auto", "fastembed") and importlib.util.find_spec("fastembed"):
            try:
                from fastembed import TextEmbedding

                self._fastembed_model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
                self.backend_name = "fastembed:BAAI/bge-small-en-v1.5"
                return
            except Exception:
                self._fastembed_model = None

        self.backend_name = "local-hashed-ngram-384"
        self._word_vec = HashingVectorizer(
            n_features=384,
            ngram_range=(1, 2),
            analyzer="word",
            alternate_sign=False,
            norm=None,
            lowercase=True,
        )
        self._char_vec = HashingVectorizer(
            n_features=384,
            ngram_range=(3, 5),
            analyzer="char_wb",
            alternate_sign=False,
            norm=None,
            lowercase=True,
        )

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if self._fastembed_model is not None:
            vecs = list(self._fastembed_model.embed(list(texts)))
            return [v.astype(float).tolist() for v in vecs]

        w_mat = self._word_vec.transform(texts).toarray()
        c_mat = self._char_vec.transform(texts).toarray()
        combined = 0.7 * w_mat + 0.3 * c_mat
        norms = np.linalg.norm(combined, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1.0, norms)
        normalized = combined / norms
        return normalized.astype(float).tolist()

    def embed_query(self, query: str) -> list[float]:
        return self.embed_texts([query])[0]


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    a = np.asarray(vec_a, dtype=np.float32)
    b = np.asarray(vec_b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def dumps_vec(vec: Sequence[float]) -> str:
    return json.dumps([round(float(x), 6) for x in vec])


def loads_vec(payload: str) -> list[float]:
    return json.loads(payload) if payload else []
