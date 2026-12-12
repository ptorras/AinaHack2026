"""Vault key search (#85, design/backend/search.md): find the key definitions that a Catalan or
Spanish description or form label refers to. Only metadata is indexed or sent to a model: each
key's label, description and aliases. Values never.

- Lexical: BM25 (search/bm25.py) over label, description and aliases, with Catalan and Spanish
  stop words (search/text.py stems_ca_es).
- Dense: `qwen3-embedding` vectors of key_text(), cached per key in `vault_key_vectors` and
  recomputed when that text or the model changes. Keys without a current vector are embedded on
  the next search (one batch; a few seconds); if the API is down they are left out of the dense
  list and the search is BM25 only.
- Fusion: RRF (search/core.py). An exact match of the query with a label or alias
  (catalog.by_alias) goes first, marked `exact`.
- Filter: `value_types` keeps only keys whose value type can hold the data.

The `reuse` / `new` / `ask` decision on top of these candidates is the naming agent's (#86).
"""

import logging
import threading
from dataclasses import dataclass

import numpy as np
from sqlalchemy import select

from app.db import AppSession
from app.schemas import KeyCandidate, ValueType, VaultKeyDef
from app.search import core, embeddings
from app.search.bm25 import BM25Index, BM25Params
from app.search.embeddings import EmbeddingError, VectorStore, text_hash
from app.search.text import stems_ca_es
from app.vault import catalog
from app.vault.models import VaultKeyVector

FIELDS = ("label", "description", "aliases")
PARAMS = BM25Params(k1=1.2, b=0.5, weights=(2.0, 1.0, 1.5))  # in FIELDS order
INSTRUCTION = ("Given a form field label or a description of personal data, retrieve the data "
               "field it refers to")
log = logging.getLogger(__name__)

EMBED_TIMEOUT_S = 60.0  # one batch of key texts; only when keys changed


def key_text(d: VaultKeyDef) -> str:
    """What the embedding model sees of a key."""
    aliases = "; ".join(a for a in d.aliases if a != d.label)
    return f"{d.label}. {d.description}" + (f" ({aliases})" if aliases else "")


@dataclass
class _Index:
    signature: tuple
    defs: dict[str, VaultKeyDef]
    corpus: core.Corpus


_cache: _Index | None = None
_lock = threading.Lock()


def _signature(defs: list[VaultKeyDef]) -> tuple:
    return (embeddings.model(), *((d.key, d.value_type, key_text(d)) for d in defs))


def _load_vectors(defs: list[VaultKeyDef], embed_missing: bool) -> VectorStore | None:
    """Current vectors of `defs` from the cache table, embedding the missing ones if asked."""
    model = embeddings.model()
    if not model:
        return None
    texts = {d.key: key_text(d) for d in defs}
    hashes = {k: text_hash(t) for k, t in texts.items()}
    with AppSession() as db:
        rows = {r.key: r for r in db.scalars(select(VaultKeyVector).where(VaultKeyVector.model == model))}
        missing = [k for k in texts if k not in rows or rows[k].text_hash != hashes[k]]
        if missing and embed_missing and embeddings.available():
            log.info("key search: embedding %d key(s) without a current vector with %s", len(missing), model)
            try:
                vectors = embeddings.embed_texts([texts[k] for k in missing], timeout=EMBED_TIMEOUT_S)
            except EmbeddingError as e:
                embeddings.mark_down(e)
            else:
                for k, v in zip(missing, vectors, strict=True):
                    row = rows.get(k) or VaultKeyVector(key=k)
                    row.model, row.text_hash, row.vector = model, hashes[k], v.astype(np.float16).tobytes()
                    rows[k] = db.merge(row)
                db.commit()
        current = [k for k in texts if k in rows and rows[k].text_hash == hashes[k]]
        if not current:
            return None
        store = VectorStore.empty(model)
        store.add(current, [hashes[k] for k in current],
                  np.stack([np.frombuffer(rows[k].vector, dtype=np.float16) for k in current]))
        return store


def _index(embed_missing: bool = True) -> _Index:
    """The index of the active catalogue, rebuilt when a definition changed."""
    global _cache
    defs = catalog.catalog()
    sig = _signature(defs)
    with _lock:
        stale = _cache is None or _cache.signature != sig
        missing_vectors = _cache is not None and _cache.corpus.vectors is None and embeddings.available()
        if stale or (embed_missing and missing_vectors):
            docs = {d.key: {"label": stems_ca_es(d.label), "description": stems_ca_es(d.description),
                            "aliases": stems_ca_es(" ; ".join(d.aliases))} for d in defs}
            vectors = _load_vectors(defs, embed_missing)
            corpus = core.Corpus(BM25Index(docs, FIELDS), PARAMS, vectors, INSTRUCTION, stems_ca_es)
            log.info("key search: index of %d keys built, %d with a vector%s", len(defs),
                     len(vectors) if vectors else 0, "" if embeddings.model() else " (EMBEDDING_MODEL empty)")
            _cache = _Index(sig, {d.key: d for d in defs}, corpus)
        return _cache


def embed_catalog() -> int:
    """Embed every key without a current vector now. Returns how many keys have one."""
    defs = catalog.catalog()
    store = _load_vectors(defs, embed_missing=True)
    return len(store) if store else 0


def search_keys(
    query: str,
    k: int = 5,
    value_types: set[ValueType] | None = None,
    dense: bool = True,
) -> list[KeyCandidate]:
    """The `k` key definitions closest to `query` (a Catalan or Spanish description or label)."""
    idx = _index(embed_missing=dense)
    allowed = {key for key, d in idx.defs.items() if value_types is None or d.value_type in value_types}
    exact = [key for key in catalog.by_alias(query) if key in allowed]
    found = core.search(idx.corpus, query, None, allowed, dense=dense)
    ranked = exact + [c for c in found if c.id not in exact]
    by_id = {c.id: c for c in found}
    log.info("key search: %s; top %s", _dense_state(idx, found, dense),
             ", ".join(f"{k}{'*' if k in exact else ''}" for k in [*exact, *(c.id for c in found if c.id not in exact)][:k]) or "none")
    top = max((c.score for c in found), default=0.0)
    out = []
    for item in ranked[:k]:
        key = item if isinstance(item, str) else item.id
        d, c = idx.defs[key], by_id.get(key)
        out.append(KeyCandidate(
            key=key, label=d.label, description=d.description, value_type=d.value_type,
            score=round((c.score if c else 0.0) + (top if key in exact else 0.0), 5),
            exact=key in exact, signals=c.signals if c else {},
        ))
    return out


def _dense_state(idx: _Index, found: list[core.Candidate], dense: bool) -> str:
    """Whether the embeddings took part in this search, for the log."""
    if not dense:
        return "BM25 only (dense off)"
    if idx.corpus.vectors is None:
        return "BM25 only (no key vectors)"
    if any("cosine" in c.signals for c in found):
        return f"BM25 + {embeddings.model()} ({len(idx.corpus.vectors)} key vectors)"
    return "BM25 only (query embedding unavailable)"


def reset() -> None:
    """Drop the in-memory index (tests)."""
    global _cache
    _cache = None
