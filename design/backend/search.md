# Backend: search (procedures and vault keys)

Status: **implemented** (#6 procedures, #85–#86 vault keys). Updates D12. Shared by two corpora: the procedure catalogue, and the catalogue of vault **key definitions** (see [vault-keys.md](vault-keys.md)). Vault **values** are never indexed, embedded or sent to a model.

## Two corpora, one pipeline

| | Procedures | Vault key catalogue |
| --- | --- | --- |
| What is indexed | Title, description, audience (public) | Label, description and aliases of each key definition (metadata, no values) |
| Size | ~2,400 procedures | Tens to a few hundred keys |
| Queries | The user's natural-language question ("vull ajuda per pagar el lloguer") | A user's Catalan description of new data (in scope). Later: form field labels (#21), procedure requirements (see "Requirement linking") |
| Languages | Catalan rows only (D12) | Catalan keys. Queries in Catalan **or Spanish** (state forms and documents) |
| Output | A ranked list | Candidates, then a decision: `reuse`, `new` or `ask` (vault-keys.md §3) |
| Index lives in | `catalogue.sqlite` + a vector file under `DATA_DIR` | `app.sqlite`, next to the key definitions |

## Models (verified on 2026-12-11 with `GET /models` on our endpoint)

| Model | Use | Notes from the test |
| --- | --- | --- |
| `qwen3-embedding` | Dense retrieval, both corpora | 4096 dimensions. Queries **must** carry an instruction prefix: on 7 Catalan/Spanish form labels against 6 keys, it got 5/7 right without the prefix and 7/7 with it (right key 0.51–0.68, runner-up ≤ 0.38, the no-match label at most 0.46). |
| `rerank` | Optional second stage for procedures | Very sharp when confident (0.80–0.99) and near zero when there is no match (0.001), but too harsh on short or Spanish labels ("Teléfono móvil" → 0.01, "C.P." → 0.05). Not used as a threshold for vault keys. |
| `catdecide-1` | The `reuse` / `new` / `ask` decision for vault keys | Picks among options with probabilities, 0.3–0.5 s per call. "Cap d'aquestes" works as an option (see below). |
| `prelude-9b` | Generating a **new** key's name, label, description and aliases (vault-keys.md §3) | As in D13. |

Everything runs through the API, so **no local model and no heavy dependency** (no torch, no `--extra search`). This replaces the "local multilingual embedding model" in D12. Without the API, search falls back to lexical only, so procedure search keeps working offline.

## Pipeline

```text
query ─▶ lexical (BM25)       ─┐
      └▶ dense (embeddings)  ─┴▶ RRF ─▶ top k ─▶ [procedures] optional rerank ─▶ results
                                              └▶ [vault keys] decision ─▶ reuse | new | ask
```

1. **Lexical:** Okapi BM25 computed in Python (`catalogue/bm25.py`, #75) over `stems()` from `catalogue/text.py`: accent folding, Catalan stop words, prefix-6 stems, per-field weights, k1 1.2, b 0.75. The index is built in memory (about 1 s for the 2,400 procedures, instant for a few hundred keys), so the vault side needs no extra table. `BM25Index` currently hard-codes the procedure fields (title, description, audience); when it moves to `app/search/` it takes the field names as a parameter, and the vault corpus uses label, description and aliases. Prefix stems join some Catalan/Spanish pairs ("telèfon"/"teléfono" → `telefo`, "nacionalitat"/"nacionalidad" → `nacion`) but not others ("naixement"/"nacimiento", "adreça"/"dirección"). The dense stage and the Spanish aliases cover the rest. The vault side adds a short Spanish stop list (`del`, `los`, `solicitante`…), so Spanish labels don't match on function words.
2. **Dense:** `qwen3-embedding`.
   - Documents are embedded as is; queries get an instruction prefix (procedures: "Given a citizen's question, retrieve the public administration procedure that answers it"; vault: "Given a form field label or a description of personal data, retrieve the data field it refers to").
   - Procedures: embedded at ingest, stored as a float16 matrix under `DATA_DIR` (2,400 × 4096 × 2 bytes ≈ 20 MB).
   - Vault keys: one vector per key over label + description + aliases, stored as a BLOB on the key's row and recomputed when any of them changes.
   - Similarity is brute-force cosine in numpy, with no vector database: a few thousand vectors take milliseconds.
3. **Fusion:** reciprocal rank fusion (k = 60) of the two lists.
4. **Procedures only:** `rerank` over the top 20. Measured in #6 (below): on by default (`RERANK_MODEL=rerank`).
5. **Vault keys only, decision:**
   - **Exact alias match** (normalised): `reuse`, with no model call.
   - Otherwise the top 5 candidates go to `catdecide-1`, with the candidates' labels plus **"Cap d'aquestes"** as options and the query as the text. Starting thresholds, to calibrate on the eval set:
     - best option is a key with p ≥ 0.90 → `reuse`;
     - best option is "Cap d'aquestes" with p ≥ 0.60 → `new`;
     - anything else → `ask`, with the keys whose p ≥ 0.15 as candidates.
   - On `new`, `prelude-9b` generates the definition (vault-keys.md §3).
   - **Type filter first:** candidates whose `value_type` cannot hold the query's type are dropped before the decision (a date field never matches a text key), as `mapping._compatible` already does.

`catdecide-1` on the test cases (options: two candidates plus "Cap d'aquestes"):

| Query | Result | Decision with the thresholds above |
| --- | --- | --- |
| "DNI/NIE del solicitante" | NIF/NIE 98.8% | `reuse` |
| "Teléfono móvil" (vs contact phone, landline) | contact phone 95.0% | `reuse` |
| "Adreça a efectes de notificació" (vs home address, postcode) | home address 81.1%, cap 15.2% | `ask` |
| "Correu electrònic" (vs phone, postcode) | cap 61.1%, phone 36.7% | `new` |

Caveats:

- Through `/chat/completions`, `catdecide-1` returns its probabilities as a **markdown table**, which we have to parse. The guide describes a structured `/systemone` endpoint, but it returns 404 on our base URL (open question 2).
- If `catdecide-1` is unavailable, the decision falls back to `prelude-9b` with a JSON schema (as `mapping.py` does), then to a margin rule on the fused scores.

### Why not the whole catalogue in the prompt

That was the first option in vault-keys.md, and it is what `mapping.py` does today with the taxonomy. It works for 25 keys, but cost grows with the catalogue, a 9B model gets worse at picking from long lists, and every key, sensitive ones included, goes to the model on every call. Retrieval sends only the top 5.

## Aliases (vault keys)

```text
vault_key_aliases   key → vault_keys.key, text, origin (seed | generated | learned | merged)
```

| Origin | Source |
| --- | --- |
| `seed` | The hand-written Catalan/Spanish synonym table in `agents/mapping.py` (`_SYNONYMS_RAW`) moves here as seed data, so the mapping agent and vault search share one list. |
| `generated` | When the naming agent creates a key, `prelude-9b` also returns Catalan synonyms and Spanish equivalents ("Matrícula del vehicle" → `número de matrícula`, `matrícula del vehículo`). |
| `learned` | Confirmations (#102, `POST /vault/catalog/{key}/aliases`): a description the user confirms as an existing key ("Sí, és la mateixa", or saving on a model-decided `reuse`) becomes an alias of that key, so it is an exact match next time. Later: every confirmed form field → key mapping adds the form label. |
| `merged` | The id and aliases of a merged key (vault-keys.md §5). |

Aliases feed both the lexical index and the key's embedding. Learned aliases from user descriptions are user text, so they go through the metadata lint (vault-keys.md §6). Form labels are public text.

## Interface

```python
class Candidate(BaseModel):
    id: str                  # procedure id or vault key
    score: float             # fused score
    signals: dict[str, float]  # bm25, cosine, rerank… for debugging and evaluation

def search(corpus: Corpus, query: str, k: int = 20, filters: dict | None = None) -> list[Candidate]: ...
```

- A `Corpus` gives the documents to index and the instruction prefix. The procedure and vault-key corpora implement it.
- The vault decision (`reuse` / `new` / `ask`) sits on top of `search()` in `vault/`, not inside it.
- Module: `app/search/`. `catalogue/text.py` and `catalogue/bm25.py` move there once #75 is merged, with `BM25Index` taking its field names as a parameter.
- Settings: `EMBEDDING_MODEL=qwen3-embedding`, `RERANK_MODEL=` (empty = off), `DECISION_MODEL=catdecide-1`. An empty value disables that stage.

## Requirement linking (follow-up, separate issue)

Procedure requirements are public, so they can be linked to keys **ahead of time**. When the catalogue is ingested, each requirement of the curated hero procedures (#10) is linked to a set of seed keys, or marked as a document, and stored in `catalogue.sqlite`. At runtime, "what do I have for this procedure?" is a set intersection with the keys that have values, with no model call. Only keys the user created themselves are linked when the procedure is opened, through the same `search()` + decision. Requirements that are documents wait for document storage (#67).

## Evaluation

- **Procedures:** `make eval-search ARGS=--compare` (`app/catalogue/eval_search.py`) on the 8 seed queries of #75 and 14 everyday-wording queries added in #6 (two in Spanish). Results (#92, 2026-12-12):

  | Query set | Mode | R@5 | R@10 | MRR |
  | --- | --- | --- | --- | --- |
  | seed | BM25 | 0.72 | 0.82 | 0.79 |
  | seed | hybrid | 0.70 | 0.80 | 0.91 |
  | seed | hybrid + rerank | 0.67 | 0.80 | 0.83 |
  | natural | BM25 | 0.11 | 0.18 | 0.09 |
  | natural | BM25 + rerank | 0.18 | 0.18 | 0.12 |
  | natural | hybrid | 0.50 | 0.71 | 0.29 |
  | natural | hybrid + rerank | 0.71 | 0.71 | 0.68 |

  Embeddings do the recall on everyday wording; rerank fixes the order. Latency: the endpoint took about 10 s per embedding request (any batch size) and 0.4–2 s per rerank, so `EMBEDDING_TIMEOUT` is 12 s, query vectors are cached, and a failure turns the stage off for 60 s. Embedding the catalogue (`make embed-catalogue`) takes about 5 min.
- **Vault keys:** the same kind of command (`eval_search`-style, opt-in because it calls the API) over the vault eval set below.
- **Vault eval set:** about 40 queries against the seed catalogue, in Catalan and Spanish: exact labels, synonyms (`DNI` → NIF), abbreviations (`C.P.`, `NAF`), near-misses that must give `ask` (mobile vs landline, notification vs home address), and data with no key that must give `new`. Measure top-1 accuracy, how often `ask` is right, and wrong `reuse` (the costly error). The spike results above are the baseline.

## Open questions

1. **Vector size.** 4096 float16 dimensions are fine at this scale (procedures: 20 MB). The endpoint ignores a `dimensions` parameter (checked in #6), so shrinking would mean truncating ourselves; not needed now.
2. **`catdecide-1` interface.** Is a structured endpoint available (the guide's `/systemone`) on the base URL we use, or do we parse the markdown table?
3. **Base URL.** `.env.example` now points at `https://api.helmcode.com/v1`, while the code default and D4/D13 still name the BSC endpoint. Our key works on the BSC base URL. Which one is canonical?
4. **Embedding latency.** About 10 s per request on 2026-12-12. If it stays that slow, consider BM25 results first and the hybrid ranking as an update in the UI.
