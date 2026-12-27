"""Text embeddings for similarity search and topic matching.

Uses a small local fastembed model when available (offline after first download).
Falls back to a dependency-free hashing embedder so ONE MEMORY always works.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from functools import lru_cache

import numpy as np

from onememory.paths import data_dir

log = logging.getLogger("onememory")

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

DIM = 384
_WORD = re.compile(r"[a-z0-9_]+")


class HashEmbedder:
    name = "hash-v1"
    dim = DIM
    same_topic_threshold = 0.35

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            words = _WORD.findall(text.lower())
            grams = words + [f"{a} {b}" for a, b in zip(words, words[1:])]
            for g in grams:
                h = hashlib.blake2b(g.encode(), digest_size=8).digest()
                idx = int.from_bytes(h[:4], "little") % self.dim
                out[row, idx] += 1.0 if h[4] & 1 else -1.0
        return _normalize(out)


class FastEmbedder:
    name = "fastembed:BAAI/bge-small-en-v1.5"
    dim = DIM
    # on mean-centered topic vectors (see Store.center); unrelated coding topics sit near 0.1
    same_topic_threshold = 0.45

    def __init__(self) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(
            "BAAI/bge-small-en-v1.5", cache_dir=str(data_dir() / "models")
        )

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        # Small batches: large ones make onnxruntime allocate GBs for attention.
        vecs = np.array(list(self._model.embed(texts, batch_size=16)), dtype=np.float32)
        return _normalize(vecs)


def _normalize(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


@lru_cache(maxsize=1)
def get_embedder():
    choice = os.environ.get("ONEMEMORY_EMBEDDER", "auto").lower()
    if choice in ("auto", "fastembed"):
        try:
            return FastEmbedder()
        except Exception as exc:  # missing package or model download failed
            if choice == "fastembed":
                raise
            log.warning("fastembed unavailable (%s); using hashing embedder", exc)
    return HashEmbedder()


def to_blob(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)
