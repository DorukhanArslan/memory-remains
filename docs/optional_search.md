# Search support matrix

This matrix describes the local core search engine. [Application records](application_memory.md) default to keyword search even with a provider. Set `search_mode="hybrid"` explicitly for those records. [Native PostgreSQL](native_postgres.md) has its own deployment and feature boundaries.

The default SDK workspace searches a local SQLite index. The host chooses which workspace and session sources a caller may use. By default, opening a workspace without an embedding provider uses keyword search. Supplying a provider enables hybrid search. An explicit `FeatureFlags` object overrides that choice.

| Capability | SDK support | What to configure or expect |
| --- | --- | --- |
| Keyword search | Built in | SQLite FTS5 uses `unicode61`. Six [interior substring queries](../tests/integration/test_cjk_retrieval_source.py) need OpenClaw’s optional trigram tokenizer. The SDK has no trigram mode or tokenizer migration. |
| Storage | Local SQLite by default | `MemoryConfig.store_path` selects a local file. The optional [PostgreSQL adapter](application_postgres.md) persists subject files across workers. Search with that file adapter still runs locally. `NativePostgresStorage` runs SQL searches. |
| Extra Markdown roots | Opt in | Set `MemoryConfig.index_extra_paths` for indexing, watching and age scoring. Discovery, tool descriptions and `memory_get` permissions remain independent. |
| Images and audio | Filename discovery only | An explicit extra root and enabled modalities can list matching extensions. The SDK does not read these files through `memory_get`, send them to a provider or create searchable media entries. Partial modality selection for indexing is unavailable. |
| Embedding provider | Host supplied | Pass an `embedding_provider` instance. The SDK does not discover credentials, install a local model, choose an offline account or switch to a secondary provider during an outage. |
| OpenAI-compatible service | Synchronous text requests | The [adapter](feature_flags.md#openai-compatible-embedding-batches) sends the exact model name, text inputs and optional output dimensions. It supports request limits and batch splitting. It has no hosted asynchronous batch jobs or query/document `input_type` fields. Text prefixes change the text itself. |
| File watcher | Opt in | Use a keyword-only `ManagedSQLiteMemoryStore` with `memory_publication="on-search"` and the memory source enabled. Its default `"on-write"` policy starts no watcher. [Lifecycle checks](../tests/unit/test_managed_memory_watcher.py) |
| Active Memory trigger plugin | Unavailable | Ordinary turn preparation does not run the separate OpenClaw trigger selector. Project context, standing reminders and host-supplied model tools have their own policies. [Trigger comparison](../tests/integration/test_optional_trigger_source.py) |

## Reject unsupported settings before opening a workspace

Pass only documented SDK arguments. For example, `MemoryConfig` raises `TypeError` naming an unexpected keyword if you pass `store`, `fts_tokenizer`, `backend`, `multimodal`, `extraPaths`, `extra_paths`, `provider` or `fallback`. The compatible embedding adapter rejects `input_type` and `batch` as constructor keywords. A host that translates a different system’s configuration should report unsupported options before discarding any fields. These constructor checks cannot validate an arbitrary nested host configuration.

Use `FeatureFlags(vector_search=False)` for an explicitly keyword-only workspace. With `FeatureFlags(vector_search=True)`, opening without an embedding provider raises `ValueError` before workspace creation, even when an API key exists in the environment. The managed watcher rejects vector-enabled configurations. [Option checks](../tests/unit/test_optional_search_capabilities.py)

## Keep discovery, reading and indexing separate

[Check a copied workspace](workspace_migration.md) before indexing. Session exports and generated reports under `memory/` can be returned as ordinary notes even when session search is disabled.

1. `MemoryWorkspace.discover_memory_files(extra_paths=...)` enumerates files. Its optional `multimodal` mapping filters extra-root names by enabled modalities and extension. Listing a name establishes neither content type nor a byte limit. A file larger than the mapping’s `maxFileBytes` may appear.
2. `create_memory_get_tool(config, extra_paths=...)` grants Markdown reads from the host’s configured roots. Directory patterns restrict eligible descendants. An explicitly configured Markdown file is eligible on its own. Supplying an extra root as a tool argument cannot extend that grant. Create a new tool when the grant changes and retire the old handle. [Read boundaries](../tests/unit/test_get_paths.py)
3. `create_memory_search_tool(config, store, extra_paths=...)` changes the description shown to the model. An [end-to-end test](../tests/unit/test_optional_search_capabilities.py) verifies that discovery, an authorized read and a description alone leave the index unchanged.
4. `MemoryConfig.index_extra_paths` grants indexing. Use it only for Markdown that the agent may search and that the configured embedding provider may receive. A hit can include a snippet and a relative citation even when reading the whole file requires a separate grant.

### Index a sibling directory

```python
from pathlib import Path
from memory_remains import FeatureFlags, Memory, MemoryConfig

workspace = Path("/srv/agent")
config = MemoryConfig(
    workspace,
    flags=FeatureFlags(vector_search=False),
    index_extra_paths=[
        {"path": "../notes", "pattern": "team/*.md", "evergreen": True},
        "docs/handbook.md",
    ],
)
with Memory.from_workspace(workspace, config=config, initialize=False, reindex=True) as memory:
    results = memory.search("handover")["results"]
```

Each entry can be a string, a `Path`, a `memory_remains.config.MemoryIndexRoot` or a mapping with a required `path`. Relative paths start at the workspace. A directory includes Markdown descendants matching the optional root-relative glob. Multiple patterns form a union. An explicitly selected Markdown file is eligible on its own. Matching `evergreen` notes keep their score as they age. Changing that flag alone takes effect on reopen without a rebuild.

The index skips symlinks, multiply linked extra files, repair directories and ignored development directories. Built-in memory, profile and private workspace paths keep their own access rules. `SubjectMemory.open` rebases roots under the shared configuration directory into each subject’s workspace. It rejects paths outside both directories. [Selection tests](../tests/unit/test_index_extra_discovery.py)

When changing a root or pattern, retire the old store and tools. Open the new configuration with `reindex=True` and the matching provider for an existing vector index. Search pauses on a scope mismatch. A provider-free reader leaves that vector index intact. A successful full rebuild removes revoked rows from the published index. Revocation does not erase raw database files, backups or embedding caches. [Scope and search tests](../tests/integration/test_index_extra_paths.py)

The managed keyword watcher tracks selected notes. While a query runs, the store checks external paths again before reusing early keyword hits. If the tool times out, only built-in memory snippets are eligible for a partial response. [Watcher tests](../tests/unit/test_index_extra_watch.py)

## Confirm a watched edit before shutdown

The watcher coalesces filesystem changes. A search may still see the previously committed snapshot while a refresh runs. To verify a specific edit, capture `versions = store.memory_watcher.capture_versions([path])` immediately after the edit. Before closing the store, call `store.wait_for_memory_watches(versions, timeout=10)` and check that the returned `status` is `"completed"`. This wait observes real deliveries and publications. It cannot trigger a refresh.

In versions with the [watcher shutdown fix](https://github.com/DorukhanArslan/memory-remains/commit/c646989f250757ceb379de8b9ea40b7c50a405c4), `close()` waits for settled changes queued behind an active publication. Earlier versions can return a deleted file in the first search after reopening when a rename and deletion overlap shutdown. Closing can still cancel changes waiting for the debounce timer. A storage failure can leave an earlier publication in place.

## Recover when a provider is unavailable

In automatic mode an existing vector index can serve its published words without a provider when the workspace, owner and source snapshot still match. Refreshing that vector index requires the provider. A rejected query embedding does not configure a replacement. Reopen with the intended provider to resume vector search. Check model, endpoint, document formatting and output width before reusing a vector space. Equal dimensions alone cannot establish compatibility. [Provider recovery](../tests/integration/test_provider_selection_source.py)

At the [cache limit](feature_flags.md#openai-compatible-embedding-batches), older unused entries in the active provider’s vector space are preferred for eviction. Global age order applies when those entries cannot supply enough space. A forced rebuild can therefore request an unchanged vector again before it reaches the corresponding file. Budget for additional requests. A failed rebuild keeps the prior published index.

A failed search can enter a one-minute cooldown. Python scopes this state to the resolved workspace, index path and agent. Two workspaces with the same agent name keep separate failures. The cooldown provides no service-wide rate limit. Keep these boundaries and the [path containment checks](../tests/unit/test_storage_boundaries.py) in place when sharing a process. [Cooldown tests](../tests/unit/test_memory_search_deadline.py)

The [compatibility guide](openclaw-2026-12-4.md) describes the OpenClaw v2026.12.4 reference. Comparisons that exercise an optional mode in OpenClaw do not imply the mode is available in Python.
