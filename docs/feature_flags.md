# Configure memory

With default settings, the SDK uses the embedding provider supplied by the host. Without one, it uses keyword search. Set `vector_search=False` to select keyword indexing explicitly.

```python
from pathlib import Path

from memory_remains import FeatureFlags, Memory, MemoryConfig

config = MemoryConfig(workspace_dir=Path("."), flags=FeatureFlags(vector_search=False))
memory = Memory.from_workspace(".", config=config)
```

### Keyword fallback

When both precise searches return no hits, the default SQLite tokenizer uses up to six additional keywords. A term such as `API` between two Han characters remains searchable. Only neighboring characters in the same Han run form a pair. Japanese queries keep whole Han runs as well as adjacent pairs.

### Hybrid search

Supply an embedding provider to combine keyword and vector scores.

```python
import os
from pathlib import Path

from memory_remains import HostKit, OpenAICompatibleEmbeddingProvider

kit = HostKit.open(
    Path("agent-memory"),
    embedding_provider=OpenAICompatibleEmbeddingProvider(
        api_key=os.environ["OPENAI_API_KEY"],
        model="text-embedding-3-small",
    ),
)
```

Set `base_url` on the provider to use another compatible endpoint. With explicit `FeatureFlags(vector_search=True)`, opening the workspace requires a provider. If an existing vector index loses its provider in automatic mode, the SDK can search its published words when the workspace, agent and source hashes still match. Refreshing that index requires the provider. Reopen with the provider to resume vector search.

| FeatureFlags field | Default | Effect when enabled |
| --- | --- | --- |
| `memory` | True | The tool factories and [HostKit](host_kit.md#recall-missing-context) can offer `memory_search` and `memory_get` to the model. |
| `vector_search` | True | Use embeddings for retrieval. |
| `text_search` | True | Use the SQLite full-text index. |
| `mmr` | True | Favor diversity when ranking hybrid results. |
| `temporal_decay` | True | Apply age-based scoring to dated notes. |
| `curated_memory_writes` | True | Offer the write operations permitted by the host policy. |
| `subject_promotion` | False | Enable manual subject consolidation. For [automatic phases](usage.md#consolidate-notes), pass `dreaming=True` when you open a subject. |

Keep at least one search mode enabled. An explicit `FeatureFlags` object takes precedence over the scoring switches in `MemoryConfig`.

### Fixed-width embedding providers

A provider can declare `output_dimensions` as a positive integer shared by query and document vectors. If an existing publication has a different width, search pauses even when the model and cache key still match. Refresh the full index with the intended provider before using vector search. The refresh can incur provider costs. A compatible alias cannot override a width mismatch.

With a declared width, both vector search paths skip stored vectors that cannot decode to that many finite numbers. A vector of zeros still has the declared width and scores zero. Keyword matches remain eligible independently.

For custom providers, include a stable identifier for model weights and document settings in `cache_key_data`. A dimension check alone cannot distinguish two different models of the same width. Omit secrets from the identifier. Providers without a declared width can still compare the shared prefix of vectors with different lengths.

### Vector score precision

`SQLiteMemoryStore.search_vector_candidates` uses the binary64 CPU scan. The initial vector pass in `search` emulates sqlite-vec 0.1.9 using float32 distance arithmetic. It preserves every finite indexed score, including zero. The two paths can produce different ties and cutoff decisions. For example, the query `[1, 0]` and document `[4, 3]` score `0.8` on the CPU and `0.7999999970197678` on the indexed path. A vector-only search with a minimum score of `0.8` excludes that indexed result.

When a valid pair has an undefined float32 distance, the SDK retries that row with the CPU calculation. This covers overflow and norms rounded to zero. A true zero vector still scores zero. If the CPU score is also nonfinite, the scan skips the row. This recovery is local to the SDK. The pinned OpenClaw SQLite worker can reject a nonfinite distance for the entire query.

The SQLite store checks the provider identity and declared width before every query, document batch, retry and split request. It also checks each response. If either value changes during a request, search retracts any partial result and returns no hits. A refresh raises `MemoryIndexSourceChangedError` and keeps the previous publication. Equivalent adapters can complete the operation. Requests already sent may still incur charges.

Custom providers should make `cache_key_data` and `index_identity_aliases` cheap, repeatable reads. The store checks the identity twice to detect a refresh that returns the previous key while changing the weights. These checks cannot make arbitrary provider callbacks atomic. Keep metadata consistent with the weights used for each request, and coordinate model updates with active searches and refreshes.

### OpenAI-compatible embedding batches

The SDK accepts an ordered list of vectors without indices or a complete set of unique, zero-based indices. Indexed replies can arrive in any order. Both query and document responses must contain exactly one nonempty vector per input with finite coordinates and consistent dimensions. A malformed response raises a `ValueError` with code `INVALID_EMBEDDING_RESPONSE`. No vector from that response enters the cache or the published index.

**Upgrade impact.** Earlier OpenAI-compatible indexes and caches cannot verify vector ownership. The first refresh with the updated adapter rebuilds that vector space from the current source files. Plan for one round of embedding requests and any associated provider costs. If automatic refresh is disabled, call `memory.store.reindex(memory.workspace)` with the provider available before vector search. Existing cache entries remain isolated under the previous key until normal eviction or cleanup. Avoid using older SDK versions or declaring those keys as compatible aliases.

Set `max_inputs_per_request` to the provider's positive document count limit. Indexing defaults to 2,048 items for `api.openai.com` and uses the existing byte budget for every endpoint. The SDK can split a rejected batch on an explicit item limit, an aggregate token limit requesting more batches, or a batch watchdog timeout. Completed, validated slices remain reusable after a later failure. The SQLite index retains its previous publication until every slice succeeds.

At the 50,000-entry cache limit, the SQLite store first evicts unused vectors belonging to the active provider or its compatible aliases. A vector qualifies for this preference only if no published chunk references its content hash and the vector predates the oldest published chunk. This gives pending writes and published content a chance to survive. Any remaining space comes from the oldest entries across all providers, with row IDs breaking timestamp ties. Eviction leaves published chunks intact.
