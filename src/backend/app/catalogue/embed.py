"""Embed the procedure catalogue for dense search (D12) and store the vectors under DATA_DIR.

Run (from src/backend, after `python -m app.catalogue.ingest`):

    uv run python -m app.catalogue.embed            # only new or changed procedures
    uv run python -m app.catalogue.embed --all      # everything again

Calls EMBEDDING_MODEL in batches, a few in parallel; the whole catalogue (2,400 procedures)
takes about 5 minutes on the hackathon endpoint. Progress is saved after every round, so an
interrupted run continues where it stopped. The search picks up the new file on its next query.
"""

import argparse
import time
from concurrent.futures import ThreadPoolExecutor

from app.catalogue.search import procedure_texts, vectors_path
from app.search import embeddings
from app.search.embeddings import VectorStore, text_hash

BATCH = 64
WORKERS = 4
TIMEOUT_S = 120.0


def embed_catalogue(everything: bool = False, batch: int = BATCH, workers: int = WORKERS,
                    progress=print) -> int:
    """Embed the procedures that have no current vector. Returns how many were embedded."""
    from app.db import catalogue_engine

    model = embeddings.model()
    if not model:
        raise SystemExit("EMBEDDING_MODEL is empty: dense search is switched off.")
    with catalogue_engine.connect() as conn:
        texts = procedure_texts(conn)
    if not texts:
        raise SystemExit("The catalogue is empty: run `python -m app.catalogue.ingest` first.")

    path = vectors_path()
    store = VectorStore.load(path)
    if everything or store is None or store.model != model:
        store = VectorStore.empty(model)
    hashes = {i: text_hash(t) for i, t in texts.items()}
    store = store.current(hashes)
    have = set(store.ids)
    todo = [i for i in texts if i not in have]
    progress(f"{len(have)} procedures already embedded, {len(todo)} to go ({model}).")

    chunks = [todo[n:n + batch] for n in range(0, len(todo), batch)]
    done, start = 0, time.monotonic()

    def run(ids: list[str]):
        return ids, embeddings.embed_texts([texts[i] for i in ids], timeout=TIMEOUT_S)

    with ThreadPoolExecutor(workers) as pool:
        for r in range(0, len(chunks), workers):
            for ids, vectors in pool.map(run, chunks[r:r + workers]):
                store.add(ids, [hashes[i] for i in ids], vectors)
                done += len(ids)
            store.save(path)
            progress(f"  {done}/{len(todo)} in {time.monotonic() - start:.0f} s")
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true", help="embed every procedure again")
    args = ap.parse_args()
    n = embed_catalogue(everything=args.all)
    print(f"Embedded {n} procedures into {vectors_path()}.")


if __name__ == "__main__":
    main()
