"""Dense retrieval with an embedding model served by the API (`qwen3-embedding`, D13).

No local model: documents are embedded once by a batch command and stored as a float16 matrix
(VectorStore), and each query is embedded at search time. Queries carry an instruction prefix,
documents don't (Qwen3-Embedding format; 5/7 → 7/7 on the spike in design/backend/search.md).

The endpoint can be slow (about 10 s per request on 2026-12-11) or down, so query embedding:
- has its own timeout (EMBEDDING_TIMEOUT, no retries) and returns None when it fails;
- after a failure, is skipped for COOLDOWN_S, so searches don't each wait for the timeout;
- caches the vectors of recent queries.
Callers fall back to lexical search when it returns None.
"""

import hashlib
import logging
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.config import get_settings

log = logging.getLogger(__name__)

COOLDOWN_S = 60.0
QUERY_FORMAT = "Instruct: {instruction}\nQuery: {query}"

_down_until = 0.0
_down_lock = threading.Lock()


class EmbeddingError(RuntimeError):
    pass


def model() -> str:
    """The embedding model; empty when dense retrieval is switched off."""
    return get_settings().embedding_model


def text_hash(text: str) -> str:
    """Fingerprint of an embedded text, to detect documents that changed since."""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _normalise(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    return m / np.where(norms == 0, 1, norms)


def embed_texts(texts: list[str], timeout: float | None = None) -> np.ndarray:
    """Unit vectors (float32, one row per text) for documents. Raises EmbeddingError."""
    from app.agents.llm import client

    name = model()
    if not name:
        raise EmbeddingError("EMBEDDING_MODEL is empty")
    try:
        opts = client().with_options(max_retries=0, **({"timeout": timeout} if timeout else {}))
        resp = opts.embeddings.create(model=name, input=texts)
    except Exception as e:  # network, auth, model missing…
        raise EmbeddingError(str(e)) from e
    rows = sorted(resp.data, key=lambda d: d.index)
    return _normalise(np.asarray([r.embedding for r in rows], dtype=np.float32))


@lru_cache(maxsize=512)
def _query_vector(name: str, instruction: str, query: str, timeout: float) -> np.ndarray:
    text = QUERY_FORMAT.format(instruction=instruction, query=query) if instruction else query
    return embed_texts([text], timeout=timeout)[0]


def available() -> bool:
    """Dense retrieval is on and not cooling down after a failure."""
    return bool(model()) and time.monotonic() >= _down_until


def mark_down(error: Exception) -> None:
    """Skip the embedding API for COOLDOWN_S after a failure."""
    global _down_until
    with _down_lock:
        _down_until = time.monotonic() + COOLDOWN_S
    log.warning("Embedding failed, lexical search only for %ss: %s", COOLDOWN_S, error)


def embed_query(query: str, instruction: str) -> np.ndarray | None:
    """Unit vector for a query, or None if dense retrieval is off or the API failed."""
    query = query.strip()
    if not query or not available():
        return None
    hits = _query_vector.cache_info().hits
    try:
        vector = _query_vector(model(), instruction, query, get_settings().embedding_timeout)
        if _query_vector.cache_info().hits > hits:
            log.info("query embedding: cached, no API call")
        return vector
    except EmbeddingError as e:
        mark_down(e)
        return None


def reset() -> None:
    """Forget the cooldown and the cached query vectors (tests, a changed model)."""
    global _down_until
    _down_until = 0.0
    _query_vector.cache_clear()


@dataclass
class VectorStore:
    """Document vectors of one corpus: unit rows in float16, with the hash of each text."""

    model: str
    ids: list[str]
    hashes: list[str]
    matrix: np.ndarray  # (len(ids), dims), float16

    @classmethod
    def empty(cls, model: str) -> "VectorStore":
        return cls(model, [], [], np.zeros((0, 0), dtype=np.float16))

    @classmethod
    def load(cls, path: Path) -> "VectorStore | None":
        if not path.exists():
            return None
        with np.load(path, allow_pickle=False) as z:
            return cls(str(z["model"]), z["ids"].tolist(), z["hashes"].tolist(), z["matrix"])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp.npz")
        np.savez(tmp, model=np.array(self.model), ids=np.array(self.ids, dtype=str),
                 hashes=np.array(self.hashes, dtype=str), matrix=self.matrix)
        tmp.replace(path)

    def __len__(self) -> int:
        return len(self.ids)

    def current(self, hashes: dict[str, str]) -> "VectorStore":
        """Only the rows whose document still exists with the same text."""
        keep = [n for n, (i, h) in enumerate(zip(self.ids, self.hashes, strict=True)) if hashes.get(i) == h]
        return VectorStore(self.model, [self.ids[n] for n in keep], [self.hashes[n] for n in keep],
                           self.matrix[keep] if keep else self.matrix[:0])

    def add(self, ids: list[str], hashes: list[str], vectors: np.ndarray) -> None:
        """Append or replace rows."""
        new = set(ids)
        keep = [n for n, i in enumerate(self.ids) if i not in new]
        old = self.matrix[keep] if len(self.ids) else np.zeros((0, vectors.shape[1]), np.float16)
        self.ids = [self.ids[n] for n in keep] + list(ids)
        self.hashes = [self.hashes[n] for n in keep] + list(hashes)
        self.matrix = np.vstack([old, vectors.astype(np.float16)])

    def top(self, query: np.ndarray, depth: int, allowed: set[str] | None = None) -> dict[str, float]:
        """id → cosine similarity for the `depth` closest documents (within `allowed`)."""
        if not self.ids:
            return {}
        sims = self.matrix.astype(np.float32) @ query.astype(np.float32)
        if allowed is not None:
            mask = np.fromiter((i in allowed for i in self.ids), dtype=bool, count=len(self.ids))
            sims = np.where(mask, sims, -np.inf)
        n = min(depth, len(self.ids))
        best = np.argpartition(-sims, n - 1)[:n]
        return {self.ids[b]: float(sims[b]) for b in best if np.isfinite(sims[b])}
